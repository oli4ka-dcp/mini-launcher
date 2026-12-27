#!/usr/bin/env python3
"""Discord-бот поддержки Мини-Лаунчера.

Возможности:
- /support — панель с кнопками «Частые вопросы», «Создать обращение», «Мои обращения»;
- FAQ по разделам с выпадающими списками;
- приватные обращения в каналах и ответы поддержки;
- /tickets, /answer, /close для администратора и роли «Поддержка»;
- динамические голосовые комнаты.

Запуск: заполните .env (DISCORD_BOT_TOKEN, DISCORD_ADMIN_USER_ID) и запустите
start-discord-bot.bat. Нужен пакет discord.py (requirements.txt).
"""
from __future__ import annotations

from contextlib import closing
import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from layout_spec import (
    CAT_ARCHIVE,
    CAT_COMMUNITY,
    CAT_STAFF,
    CAT_SUPPORT,
    CAT_TICKETS,
    CAT_WELCOME,
    CH_GENERAL,
    CH_GUIDE,
    CH_IDEAS,
    CH_LOGS,
    CH_NEWS,
    CH_PANEL,
    CH_RULES,
    CH_SCREENSHOTS,
    COLOR,
    COLOR_ERR,
    COLOR_OK,
    INSTALLER_URL,
    LAUNCHER_VERSION,
    SITE_URL,
    STAFF_ROLE_ID as DEFAULT_STAFF_ROLE_ID,
    STAFF_ROLE_NAME,
    TICKET_CATEGORIES,
    TICKET_CATEGORY_LABELS,
    TITLE_GENERAL,
    TITLE_GUIDE,
    TITLE_IDEAS,
    TITLE_NEWS,
    TITLE_PANEL,
    TITLE_RULES,
    TITLE_SCREENSHOTS,
    VOICE_GATEWAY,
    VOICE_MAIN,
    VOICE_TEMP_LIMIT,
    VOICE_TEMP_MAX_NAME,
    VOICE_TEMP_PREFIX,
)

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger("minilauncher.discord")


def allow_dm_and_user_install(func):
    func = app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)(func)
    func = app_commands.allowed_installs(guilds=True, users=True)(func)
    return func


def load_dotenv_file(path: Path) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


load_dotenv_file(BASE_DIR / ".env")
TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
try:
    ADMIN_USER_ID = int(os.environ.get("DISCORD_ADMIN_USER_ID", "0") or 0)
except ValueError:
    ADMIN_USER_ID = 0
try:
    GUILD_ID = int(os.environ.get("DISCORD_GUILD_ID", "0") or 0)
except ValueError:
    GUILD_ID = 0
DB_PATH = BASE_DIR / "discord_tickets.db"
FAQ_PATH = BASE_DIR.parent / "telegram-bot" / "faq.json"
MAX_TEXT = 2000

INFO_CATEGORY_NAME = CAT_WELCOME
COMMUNITY_CATEGORY_NAME = CAT_COMMUNITY
VOICE_CATEGORY_NAME = COMMUNITY_CATEGORY_NAME
SUPPORT_CATEGORY_NAME = CAT_SUPPORT
TICKETS_CATEGORY_NAME = CAT_TICKETS
ARCHIVE_CATEGORY_NAME = CAT_ARCHIVE
ADMIN_CATEGORY_NAME = CAT_STAFF
VOICE_PERMANENT_NAME = VOICE_MAIN
VOICE_GATEWAY_NAME = VOICE_GATEWAY
VOICE_EXTRA_NAMES: tuple[str, ...] = ()

CATEGORIES = list(TICKET_CATEGORIES)
CATEGORY_LABELS = dict(TICKET_CATEGORY_LABELS)
FAQ_CATEGORIES = [
    ("setup", "🚀 Установка и запуск", "Первый запуск, Java и обновления"),
    ("mods", "🧩 Моды и каталог", "Моды, ресурспаки и шейдеры"),
    ("custom", "🎨 Скины и темы", "Ely.by и оформление лаунчера"),
    ("server", "🌐 Серверы", "Сервер без белого IP и сеть"),
    ("account", "🔐 Аккаунт и профиль", "Microsoft и офлайн-профиль"),
    ("other", "📜 Логи и помощь", "Логи и как сообщить о проблеме"),
]
FAQ_CATEGORY_LABELS = {key: (label, desc) for key, label, desc in FAQ_CATEGORIES}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def clip(text: Any, limit: int) -> str:
    value = str(text or "")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(db()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                text TEXT NOT NULL,
                guild_id INTEGER NOT NULL DEFAULT 0,
                channel_id INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER NOT NULL,
                sender TEXT NOT NULL DEFAULT 'user',
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_discord_messages_ticket ON messages(ticket_id, id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS guild_config (
                guild_id INTEGER PRIMARY KEY,
                support_channel_id INTEGER NOT NULL DEFAULT 0,
                rules_channel_id INTEGER NOT NULL DEFAULT 0,
                tickets_category_id INTEGER NOT NULL DEFAULT 0,
                archive_category_id INTEGER NOT NULL DEFAULT 0,
                log_channel_id INTEGER NOT NULL DEFAULT 0,
                staff_role_id INTEGER NOT NULL DEFAULT 0,
                panel_message_id INTEGER NOT NULL DEFAULT 0,
                rules_message_id INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def load_faq() -> list[dict[str, str]]:
    for path in (FAQ_PATH, BASE_DIR / "faq.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            data = None
    if not isinstance(data, list):
        return []
    result = []
    for item in data:
        if isinstance(item, dict) and item.get("id") and item.get("title") and item.get("answer"):
            category = str(item.get("category") or "other")
            if category not in FAQ_CATEGORY_LABELS:
                category = "other"
            result.append({
                "id": str(item["id"]),
                "title": str(item["title"]),
                "answer": str(item["answer"]),
                "category": category,
                "emoji": str(item.get("emoji") or "❓"),
            })
    return result


FAQ = load_faq()


def faq_in_category(category: str) -> list[dict[str, str]]:
    return [item for item in FAQ if item["category"] == category]


def find_faq(item_id: str) -> dict[str, str] | None:
    for item in FAQ:
        if item["id"] == item_id:
            return item
    return None


def status_label(status: str) -> str:
    return {"open": "ожидает ответа", "answered": "есть ответ", "closed": "закрыто"}.get(status, status)


def status_icon(status: str) -> str:
    return {"open": "🟡", "answered": "🟢", "closed": "⚫"}.get(status, "⚪")


def category_icon(category: str) -> str:
    text = str(category or "").strip()
    if not text:
        return "📌"
    first = text.split()[0]
    return first if len(first) <= 4 and not first.isalnum() else "📌"


# ------------------------------------------------------------------ база
def create_ticket(user_id: int, username: str, text: str, category: str, guild_id: int, channel_id: int) -> int:
    ts = now_iso()
    with closing(db()) as conn:
        cur = conn.execute(
            "INSERT INTO tickets (user_id, username, category, text, guild_id, channel_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, username, category, text, guild_id, channel_id, ts, ts),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_ticket(ticket_id: int) -> sqlite3.Row | None:
    with closing(db()) as conn:
        return conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()


def get_messages(ticket_id: int) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute("SELECT * FROM messages WHERE ticket_id = ? ORDER BY id ASC LIMIT 300", (ticket_id,)).fetchall()


def add_message(ticket_id: int, sender: str, text: str) -> int:
    with closing(db()) as conn:
        cur = conn.execute(
            "INSERT INTO messages (ticket_id, sender, text, created_at) VALUES (?, ?, ?, ?)",
            (ticket_id, sender, text, now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_ticket(ticket_id: int, status: str) -> None:
    with closing(db()) as conn:
        conn.execute("UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?", (status, now_iso(), ticket_id))
        conn.commit()


def get_user_tickets(user_id: int, limit: int = 25) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM tickets WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()


def get_recent_tickets(limit: int = 25) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM tickets ORDER BY CASE status WHEN 'closed' THEN 1 ELSE 0 END, id DESC LIMIT ?",
            (limit,),
        ).fetchall()


def get_ticket_stats() -> dict[str, int]:
    stats = {"open": 0, "answered": 0, "closed": 0}
    with closing(db()) as conn:
        for row in conn.execute("SELECT status, COUNT(*) AS c FROM tickets GROUP BY status"):
            stats[str(row["status"])] = int(row["c"] or 0)
    return stats


def is_admin(user_id: int) -> bool:
    return bool(ADMIN_USER_ID) and int(user_id) == ADMIN_USER_ID


def is_support_member(user: discord.abc.User | None, guild: discord.Guild | None = None) -> bool:
    if user is None:
        return False
    if is_admin(int(user.id)):
        return True
    member = user if isinstance(user, discord.Member) else None
    if member is None and guild is not None:
        member = guild.get_member(int(user.id))
    if member is None:
        return False
    config = get_guild_config(member.guild.id) or {}
    staff_role_id = int(config.get("staff_role_id") or DEFAULT_STAFF_ROLE_ID)
    return bool(staff_role_id) and any(role.id == staff_role_id for role in member.roles)


def get_open_ticket_for_user(guild_id: int, user_id: int) -> sqlite3.Row | None:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM tickets WHERE guild_id = ? AND user_id = ? AND status != 'closed' ORDER BY id DESC LIMIT 1",
            (int(guild_id), int(user_id)),
        ).fetchone()


def set_ticket_channel(ticket_id: int, channel_id: int) -> None:
    with closing(db()) as conn:
        conn.execute("UPDATE tickets SET channel_id = ?, updated_at = ? WHERE id = ?", (int(channel_id), now_iso(), int(ticket_id)))
        conn.commit()


def get_guild_config(guild_id: int) -> dict[str, Any] | None:
    with closing(db()) as conn:
        row = conn.execute("SELECT * FROM guild_config WHERE guild_id = ?", (int(guild_id),)).fetchone()
    return {k: row[k] for k in row.keys()} if row else None


def save_guild_config(guild_id: int, **fields: Any) -> dict[str, Any]:
    current = get_guild_config(guild_id) or {
        "guild_id": int(guild_id),
        "support_channel_id": 0,
        "rules_channel_id": 0,
        "tickets_category_id": 0,
        "archive_category_id": 0,
        "log_channel_id": 0,
        "staff_role_id": 0,
        "panel_message_id": 0,
        "rules_message_id": 0,
    }
    current.update(fields)
    current["updated_at"] = now_iso()
    with closing(db()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO guild_config (guild_id, support_channel_id, rules_channel_id, tickets_category_id, archive_category_id, log_channel_id, staff_role_id, panel_message_id, rules_message_id, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(guild_id),
                int(current.get("support_channel_id") or 0),
                int(current.get("rules_channel_id") or 0),
                int(current.get("tickets_category_id") or 0),
                int(current.get("archive_category_id") or 0),
                int(current.get("log_channel_id") or 0),
                int(current.get("staff_role_id") or 0),
                int(current.get("panel_message_id") or 0),
                int(current.get("rules_message_id") or 0),
                current["updated_at"],
            ),
        )
        conn.commit()
    return current


def _member_overwrite(*, send: bool = True, manage_messages: bool = True) -> discord.PermissionOverwrite:
    return discord.PermissionOverwrite(
        view_channel=True,
        send_messages=send,
        read_message_history=True,
        manage_messages=manage_messages,
        manage_channels=True,
        embed_links=True,
        attach_files=True,
        add_reactions=True,
    )


def staff_overwrites(guild: discord.Guild, config: dict[str, Any], *, everyone_view: bool, everyone_send: bool = False) -> dict[Any, discord.PermissionOverwrite]:
    overwrites: dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=everyone_view,
            send_messages=everyone_send,
            read_message_history=everyone_view,
            create_public_threads=everyone_send,
            create_private_threads=everyone_send,
            send_messages_in_threads=everyone_send,
        ),
        guild.me: _member_overwrite(),
    }
    admin_member = guild.get_member(ADMIN_USER_ID) if ADMIN_USER_ID else None
    if admin_member is not None:
        overwrites[admin_member] = _member_overwrite()
    staff_role = guild.get_role(int(config.get("staff_role_id") or 0)) if config.get("staff_role_id") else None
    if staff_role is not None:
        overwrites[staff_role] = _member_overwrite()
    return overwrites


def ticket_channel_overwrites(guild: discord.Guild, config: dict[str, Any], member: discord.Member) -> dict[Any, discord.PermissionOverwrite]:
    overwrites: dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False, send_messages=False, read_message_history=False),
        guild.me: _member_overwrite(),
        member: _member_overwrite(),
    }
    admin_member = guild.get_member(ADMIN_USER_ID) if ADMIN_USER_ID else None
    if admin_member is not None:
        overwrites[admin_member] = _member_overwrite()
    staff_role = guild.get_role(int(config.get("staff_role_id") or 0)) if config.get("staff_role_id") else None
    if staff_role is not None:
        overwrites[staff_role] = _member_overwrite()
    return overwrites


async def send_log(guild: discord.Guild | None, title: str, description: str) -> None:
    if guild is None:
        return
    config = get_guild_config(guild.id)
    if not config or not config.get("log_channel_id"):
        return
    channel = guild.get_channel(int(config["log_channel_id"]))
    if channel is None:
        return
    try:
        await channel.send(embed=discord.Embed(title=title, description=description[:4000], color=COLOR))
    except Exception:  # noqa: BLE001
        pass


def server_panel_embed() -> discord.Embed:
    embed = discord.Embed(
        title=TITLE_PANEL,
        description=(
            "Нужна помощь с лаунчером? Выберите действие ниже.\n\n"
            "Никогда не отправляйте пароль Microsoft, коды входа и платёжные данные."
        ),
        color=COLOR,
    )
    embed.set_footer(text="MiniLauncher")
    return embed


def rules_embed() -> discord.Embed:
    embed = discord.Embed(
        title=TITLE_RULES,
        description=(
            "1. Уважение: без оскорблений, травли и токсичного поведения.\n"
            "2. Тематика: пишите в подходящих каналах, без спама и рекламы.\n"
            "3. Безопасность: не отправляйте пароли, коды входа и платёжные данные.\n"
            "4. Контент: без NSFW, шок-контента и запрещённых материалов.\n"
            "5. Поддержка: опишите проблему подробно и приложите лог из `%APPDATA%\\MiniLauncher\\logs`; обращения — в <#{{support}}>.\n"
            "6. Модерация: спорные ситуации решайте в личных сообщениях с администрацией."
        ),
        color=COLOR,
    )
    embed.set_footer(text="MiniLauncher")
    return embed


async def setup_guild(guild: discord.Guild, admin_member: discord.Member) -> dict[str, Any]:
    if guild.me is None:
        raise RuntimeError("Не удалось определить участника бота на сервере.")
    if not (guild.me.guild_permissions.manage_channels and guild.me.guild_permissions.manage_roles):
        raise PermissionError("Боту нужны права «Управление каналами» и «Управление ролями». Пригласите его заново по ссылке с нужными правами.")
    config = get_guild_config(guild.id) or {}
    staff_role = guild.get_role(int(config.get("staff_role_id") or 0)) if config.get("staff_role_id") else None
    if staff_role is None:
        staff_role = guild.get_role(DEFAULT_STAFF_ROLE_ID) or discord.utils.get(guild.roles, name=STAFF_ROLE_NAME)
    if staff_role is None:
        try:
            staff_role = await guild.create_role(
                name=STAFF_ROLE_NAME,
                colour=discord.Colour(COLOR),
                mentionable=False,
                reason="Настройка поддержки MiniLauncher",
            )
        except discord.Forbidden:
            staff_role = None
    config = save_guild_config(guild.id, staff_role_id=staff_role.id if staff_role else 0)

    async def ensure_category(name: str, *, everyone_view: bool, everyone_send: bool = False) -> discord.CategoryChannel:
        overwrites = staff_overwrites(guild, config, everyone_view=everyone_view, everyone_send=everyone_send)
        category = discord.utils.get(guild.categories, name=name)
        if category is None:
            category = await guild.create_category(name, overwrites=overwrites, reason="Настройка поддержки MiniLauncher")
        else:
            await category.edit(overwrites=overwrites)
        return category

    async def ensure_channel(
        name: str,
        category: discord.CategoryChannel,
        *,
        everyone_view: bool,
        topic: str,
        everyone_send: bool = False,
    ) -> discord.TextChannel:
        overwrites = staff_overwrites(guild, config, everyone_view=everyone_view, everyone_send=everyone_send)
        channel = discord.utils.get(category.text_channels, name=name) or discord.utils.get(guild.text_channels, name=name)
        if channel is None:
            channel = await category.create_text_channel(name, overwrites=overwrites, topic=topic[:1024], reason="Настройка поддержки MiniLauncher")
        else:
            await channel.edit(category=category, overwrites=overwrites, topic=topic[:1024])
        return channel

    async def ensure_forum(
        name: str,
        category: discord.CategoryChannel,
        *,
        everyone_view: bool,
        everyone_send: bool,
        topic: str,
    ) -> discord.ForumChannel:
        overwrites = staff_overwrites(guild, config, everyone_view=everyone_view, everyone_send=everyone_send)
        channel = discord.utils.get(category.forums, name=name) if hasattr(category, "forums") else None
        if channel is None:
            channel = next(
                (c for c in guild.channels if getattr(c, "type", None) == discord.ChannelType.forum and c.name == name),
                None,
            )
        if channel is None:
            channel = await category.create_forum(
                name,
                topic=topic[:1024],
                overwrites=overwrites,
                reason="Настройка поддержки MiniLauncher",
            )
        else:
            await channel.edit(category=category, overwrites=overwrites, topic=topic[:1024])
        return channel

    info_category = await ensure_category(INFO_CATEGORY_NAME, everyone_view=True)
    community_category = await ensure_category(COMMUNITY_CATEGORY_NAME, everyone_view=True, everyone_send=True)
    support_category = await ensure_category(SUPPORT_CATEGORY_NAME, everyone_view=True)
    admin_category = await ensure_category(ADMIN_CATEGORY_NAME, everyone_view=False)
    rules_channel = await ensure_channel(CH_RULES, info_category, everyone_view=True, topic="Правила сервера и полезные ссылки")
    news_channel = await ensure_channel(CH_NEWS, info_category, everyone_view=True, topic="Обновления Мини-Лаунчера и жизнь сервера")
    guide_channel = await ensure_channel(CH_GUIDE, info_category, everyone_view=True, topic="Установка и файлы лаунчера")
    ideas_channel = await ensure_forum(
        CH_IDEAS, community_category,
        everyone_view=True, everyone_send=True,
        topic="Идеи и предложения по улучшению Мини-Лаунчера",
    )
    support_channel = await ensure_channel(CH_PANEL, support_category, everyone_view=True, topic="Частые вопросы и обращения в поддержку MiniLauncher")
    log_channel = await ensure_channel(CH_LOGS, admin_category, everyone_view=False, topic="Журнал обращений и действий поддержки")

    config = save_guild_config(
        guild.id,
        support_channel_id=support_channel.id,
        rules_channel_id=rules_channel.id,
        log_channel_id=log_channel.id,
    )

    panel_view = SupportPanelView()
    panel_message = None
    if config.get("panel_message_id"):
        try:
            panel_message = await support_channel.fetch_message(int(config["panel_message_id"]))
            await panel_message.edit(embed=server_panel_embed(), view=panel_view)
        except Exception:  # noqa: BLE001
            panel_message = None
    if panel_message is None:
        panel_message = await support_channel.send(embed=server_panel_embed(), view=panel_view)
        save_guild_config(guild.id, panel_message_id=panel_message.id)

    rules_embed_obj = rules_embed()
    if "{{support}}" in (rules_embed_obj.description or ""):
        rules_embed_obj.description = rules_embed_obj.description.replace("{{support}}", support_channel.mention)
    for idx, field in enumerate(rules_embed_obj.fields):
        if "{{support}}" in field.value:
            rules_embed_obj.set_field_at(
                idx,
                name=field.name,
                value=field.value.replace("{{support}}", support_channel.mention),
                inline=field.inline,
            )
    rules_message = None
    if config.get("rules_message_id"):
        try:
            rules_message = await rules_channel.fetch_message(int(config["rules_message_id"]))
            await rules_message.edit(embed=rules_embed_obj)
        except Exception:  # noqa: BLE001
            rules_message = None
    if rules_message is None:
        rules_message = await rules_channel.send(embed=rules_embed_obj)
        save_guild_config(guild.id, rules_message_id=rules_message.id)

    await send_log(
        guild,
        "⚙️ Сервер поддержки настроен",
        f"Администратор: {admin_member.mention}\nКанал поддержки: {support_channel.mention}\nЛоги: {log_channel.mention}",
    )
    return {
        "support_channel": support_channel,
        "rules_channel": rules_channel,
        "log_channel": log_channel,
        "staff_role": staff_role,
    }


async def ensure_ticket_category(guild: discord.Guild, kind: str = "tickets") -> discord.CategoryChannel:
    config = get_guild_config(guild.id) or save_guild_config(guild.id)
    name = TICKETS_CATEGORY_NAME if kind == "tickets" else ARCHIVE_CATEGORY_NAME
    key = "tickets_category_id" if kind == "tickets" else "archive_category_id"
    category = None
    raw_id = int(config.get(key) or 0)
    if raw_id:
        category = guild.get_channel(raw_id)
        if category is None:
            try:
                category = await guild.fetch_channel(raw_id)
            except Exception:  # noqa: BLE001
                category = None
    if not isinstance(category, discord.CategoryChannel):
        category = discord.utils.get(guild.categories, name=name)
    if category is None:
        overwrites = staff_overwrites(guild, config, everyone_view=False, everyone_send=False)
        category = await guild.create_category(name, overwrites=overwrites, reason="Категория обращений MiniLauncher")
    if int(config.get(key) or 0) != category.id:
        save_guild_config(guild.id, **{key: category.id})
    return category


async def create_ticket_channel(guild: discord.Guild, member: discord.Member, category_key: str, text: str) -> tuple[int | None, discord.TextChannel | None, bool]:
    existing = get_open_ticket_for_user(guild.id, member.id)
    if existing and int(existing["channel_id"] or 0):
        channel = guild.get_channel(int(existing["channel_id"]))
        if channel is not None:
            return None, channel, True
        update_ticket(int(existing["id"]), "closed")
    tickets_category = await ensure_ticket_category(guild, "tickets")
    config = get_guild_config(guild.id) or save_guild_config(guild.id, tickets_category_id=tickets_category.id)
    category = CATEGORY_LABELS.get(category_key, "Другое")
    ticket_id = create_ticket(member.id, member.name, text, category, guild.id, 0)
    add_message(ticket_id, "user", text)
    base = re.sub(r"[^a-z0-9-]+", "-", member.name.lower()).strip("-")[:18] or "user"
    channel_name = f"ticket-{ticket_id:04d}-{base}"[:100]
    try:
        channel = await guild.create_text_channel(
            channel_name,
            category=tickets_category,
            overwrites=ticket_channel_overwrites(guild, config, member),
            topic=f"Обращение #{ticket_id} · {category} · {member}"[:1024],
            reason=f"Обращение MiniLauncher #{ticket_id}",
        )
    except Exception:
        with closing(db()) as conn:
            conn.execute("DELETE FROM messages WHERE ticket_id = ?", (ticket_id,))
            conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
            conn.commit()
        raise
    set_ticket_channel(ticket_id, channel.id)
    ticket = get_ticket(ticket_id)
    embed = build_ticket_embed(ticket, get_messages(ticket_id), title=f"🎫 Обращение #{ticket_id}")
    embed.add_field(
        name="Как общаться",
        value="Пишите сообщения прямо в этот канал — администратор увидит их здесь. Кнопка ниже закрывает обращение и переносит канал в архив.",
        inline=False,
    )
    content = f"<@{member.id}>" + (f" <@{ADMIN_USER_ID}>" if ADMIN_USER_ID else "")
    await channel.send(
        content=content,
        embed=embed,
        view=GuildTicketView(ticket_id),
        allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
    )
    await send_log(
        guild,
        f"🆕 Новое обращение #{ticket_id}",
        f"Пользователь: {member.mention} ({member.name})\nТема: {category}\nКанал: {channel.mention}\n\n{text[:2000]}",
    )
    return ticket_id, channel, False


# ------------------------------------------------------------------ embeds
def panel_embed() -> discord.Embed:
    embed = discord.Embed(
        title="Поддержка MiniLauncher",
        description=(
            "Личный бот поддержки **Мини-Лаунчера**.\n\n"
            "Выберите действие ниже: скачать лаунчер, посмотреть частые вопросы, "
            "создать обращение или проверить его статус.\n\n"
            "Никогда не отправляйте пароль Microsoft, коды входа и платёжные данные."
        ),
        color=COLOR,
    )
    embed.set_footer(text="MiniLauncher • бот поддержки")
    return embed


def faq_menu_embed() -> discord.Embed:
    sections = []
    for key, label, _desc in FAQ_CATEGORIES:
        count = len(faq_in_category(key))
        if count:
            sections.append(f"{label} — **{count}**")
    embed = discord.Embed(
        title="❓ Частые вопросы",
        description="Собрали ответы на самые частые вопросы о Мини-Лаунчере.\nВыберите раздел в списке ниже.\n\n" + "\n".join(sections),
        color=COLOR,
    )
    embed.set_footer(text="Если ответа нет — нажмите «Создать обращение» в панели поддержки")
    return embed


def faq_category_embed(category: str) -> discord.Embed:
    label, desc = FAQ_CATEGORY_LABELS.get(category, FAQ_CATEGORY_LABELS["other"])
    items = faq_in_category(category)
    lines = "\n".join(f"{item['emoji']} {item['title']}" for item in items) or "В этом разделе пока нет статей."
    return discord.Embed(title=label, description=f"*{desc}*\n\n{lines}", color=COLOR)


def faq_item_embed(item: dict[str, str]) -> discord.Embed:
    embed = discord.Embed(title=f"{item.get('emoji', '❓')} {item['title']}", description=item["answer"][:4000], color=COLOR)
    return embed


def build_ticket_embed(
    ticket: sqlite3.Row,
    messages: list[sqlite3.Row],
    *,
    admin_view: bool = False,
    title: str = "",
    notice: str = "",
) -> discord.Embed:
    status = str(ticket["status"] or "open")
    embed = discord.Embed(title=title or f"📋 Обращение #{ticket['id']}", color=COLOR if status != "closed" else 0x555555)
    embed.add_field(name="Статус", value=f"{status_icon(status)} {status_label(status)}", inline=True)
    embed.add_field(name="Тема", value=clip(ticket["category"] or "📌 Другое", 60), inline=True)
    if admin_view:
        embed.add_field(name="Пользователь", value=f"{ticket['username']} (<@{ticket['user_id']}>)", inline=False)
    if int(ticket["guild_id"] or 0) and int(ticket["channel_id"] or 0):
        embed.add_field(name="Канал обращения", value=f"<#{ticket['channel_id']}>", inline=False)
    items = [{"sender": str(m["sender"] or "user"), "text": str(m["text"] or "")} for m in messages]
    if not items:
        items = [{"sender": "user", "text": str(ticket["text"] or "")}]
    blocks: list[str] = []
    total = 0
    for item in reversed(items):
        sender = item["sender"]
        text = item["text"].strip()
        if not text:
            continue
        if sender == "system":
            block = f"*{clip(text, 400)}*"
        else:
            if len(text) > 500:
                text = text[:497] + "…"
            who = "💬 **Поддержка**" if sender == "admin" else f"👤 **{ticket['username'] or 'Пользователь'}**"
            block = f"{who}\n{text}"
        if blocks and total + len(block) > 3200:
            break
        blocks.append(block)
        total += len(block) + 2
    blocks.reverse()
    description = "\n\n".join(blocks)[:3900]
    if notice:
        description = f"**{notice}**\n\n{description}"
    embed.description = description or "Сообщений пока нет."
    embed.set_footer(text="Нажмите «Дополнить» или «Ответить» ниже")
    return embed


def answer_embed(ticket_id: int, answer_text: str) -> discord.Embed:
    embed = discord.Embed(title="💬 Ответ поддержки", description=f"Обращение **#{ticket_id}**\n\n{answer_text[:3900]}", color=COLOR_OK)
    return embed


def closed_embed(ticket_id: int) -> discord.Embed:
    return discord.Embed(
        title=f"🔒 Обращение #{ticket_id} закрыто",
        description="Если вопрос остался — создайте новое обращение.",
        color=0x555555,
    )


# ------------------------------------------------------------------ модальные окна
class NewTicketModal(discord.ui.Modal, title="Новое обращение"):
    text = discord.ui.TextInput(
        label="Опишите вопрос или проблему",
        style=discord.TextStyle.paragraph,
        placeholder="Версия лаунчера, что делали и что произошло",
        max_length=MAX_TEXT,
        required=True,
    )

    def __init__(self, category_key: str):
        super().__init__()
        self.category_key = category_key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=interaction.guild is not None, thinking=True)
        category = CATEGORY_LABELS.get(self.category_key, "📌 Другое")
        text = str(self.text.value).strip()
        guild = interaction.guild
        guild_config = get_guild_config(guild.id) if guild is not None else None
        if guild is not None and guild_config and guild_config.get("tickets_category_id"):
            member = guild.get_member(int(interaction.user.id)) or interaction.user
            try:
                ticket_id, channel, existing = await create_ticket_channel(guild, member, self.category_key, text)
            except Exception as exc:  # noqa: BLE001
                await interaction.followup.send(f"Не удалось создать канал обращения: {exc}"[:1800], ephemeral=True)
                return
            if channel is None:
                await interaction.followup.send("Не удалось создать канал обращения.", ephemeral=True)
                return
            link_view = discord.ui.View()
            link_view.add_item(discord.ui.Button(label="Перейти в обращение", url=channel.jump_url, style=discord.ButtonStyle.link))
            if existing or ticket_id is None:
                await interaction.followup.send(f"У вас уже есть открытое обращение: <#{channel.id}>", view=link_view, ephemeral=True)
            else:
                await interaction.followup.send(f"✅ Обращение #{ticket_id} создано: <#{channel.id}>", view=link_view, ephemeral=True)
            return
        ticket_id = create_ticket(
            int(interaction.user.id),
            interaction.user.name,
            text,
            category,
            int(interaction.guild_id or 0),
            int(interaction.channel_id or 0),
        )
        add_message(ticket_id, "user", text)
        ticket = get_ticket(ticket_id)
        await notify_admin_new_ticket(ticket)
        embed = build_ticket_embed(ticket, get_messages(ticket_id), title=f"Обращение #{ticket_id} создано")
        await interaction.followup.send(
            embed=embed,
            view=UserTicketView(ticket_id),
            ephemeral=interaction.guild is not None,
        )


class UserReplyModal(discord.ui.Modal, title="Дополнить обращение"):
    text = discord.ui.TextInput(
        label="Сообщение по обращению",
        style=discord.TextStyle.paragraph,
        placeholder="Добавьте подробности или уточните вопрос",
        max_length=MAX_TEXT,
        required=True,
    )

    def __init__(self, ticket_id: int):
        super().__init__(title=f"Дополнить #{ticket_id}"[:45])
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=interaction.guild is not None, thinking=True)
        ticket = get_ticket(self.ticket_id)
        if not ticket or int(ticket["user_id"]) != int(interaction.user.id):
            await interaction.followup.send("Обращение не найдено.", ephemeral=True)
            return
        if str(ticket["status"]) == "closed":
            await interaction.followup.send("Обращение закрыто. Создайте новое обращение.", ephemeral=True)
            return
        text = str(self.text.value).strip()
        add_message(self.ticket_id, "user", text)
        update_ticket(self.ticket_id, "open")
        await notify_admin_user_message(self.ticket_id, ticket["username"], text)
        ticket = get_ticket(self.ticket_id)
        embed = build_ticket_embed(ticket, get_messages(self.ticket_id), title=f"Сообщение отправлено · #{self.ticket_id}")
        await interaction.followup.send(
            embed=embed,
            view=UserTicketView(self.ticket_id),
            ephemeral=interaction.guild is not None,
        )


class AdminReplyModal(discord.ui.Modal):
    text = discord.ui.TextInput(
        label="Ответ пользователю",
        style=discord.TextStyle.paragraph,
        placeholder="Напишите ответ — он уйдёт пользователю в личные сообщения",
        max_length=MAX_TEXT,
        required=True,
    )

    def __init__(self, ticket_id: int):
        super().__init__(title=f"Ответ на обращение #{ticket_id}"[:45])
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_support_member(interaction.user, interaction.guild):
            await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
            return
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)
        ticket = get_ticket(self.ticket_id)
        if not ticket:
            await interaction.followup.send("Обращение не найдено.", ephemeral=True)
            return
        if str(ticket["status"]) == "closed":
            await interaction.followup.send("Обращение уже закрыто.", ephemeral=True)
            return
        answer = str(self.text.value).strip()
        add_message(self.ticket_id, "admin", answer)
        update_ticket(self.ticket_id, "answered")
        ok = await send_answer_to_user(ticket, answer)
        if ok:
            embed = discord.Embed(title=f"✅ Ответ по обращению #{self.ticket_id} отправлен", color=COLOR_OK)
        else:
            embed = discord.Embed(
                title=f"⚠️ Ответ сохранён, но ЛС пользователю не доставлены",
                description="У пользователя закрыты личные сообщения, и исходный канал недоступен.",
                color=COLOR_ERR,
            )
        await interaction.followup.send(embed=embed, ephemeral=True)


# ------------------------------------------------------------------ views
class FaqQuestionSelect(discord.ui.Select):
    def __init__(self, category: str):
        self.category = category
        items = faq_in_category(category)
        options = [
            discord.SelectOption(label=f"{item['emoji']} {item['title']}"[:100], value=item["id"], description="Нажмите, чтобы открыть ответ")
            for item in items
        ] or [discord.SelectOption(label="Нет вопросов", value="none")]
        super().__init__(placeholder="Выберите вопрос", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        item = find_faq(self.values[0])
        if not item:
            await interaction.response.defer()
            return
        await interaction.response.edit_message(embed=faq_item_embed(item), view=FaqAnswerView(self.category))


class FaqCategoryView(discord.ui.View):
    def __init__(self, category: str):
        super().__init__(timeout=300)
        self.category = category
        self.add_item(FaqQuestionSelect(category))

    @discord.ui.button(label="⬅️ К разделам", style=discord.ButtonStyle.secondary, row=1)
    async def back_categories(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=faq_menu_embed(), view=FaqCategoriesView())

    @discord.ui.button(label="🏠 В меню", style=discord.ButtonStyle.secondary, row=1)
    async def back_menu(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())


class FaqAnswerView(discord.ui.View):
    def __init__(self, category: str):
        super().__init__(timeout=300)
        self.category = category

    @discord.ui.button(label="⬅️ К разделу", style=discord.ButtonStyle.secondary)
    async def back_category(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=faq_category_embed(self.category), view=FaqCategoryView(self.category))

    @discord.ui.button(label="❓ Другие разделы", style=discord.ButtonStyle.secondary)
    async def back_all(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=faq_menu_embed(), view=FaqCategoriesView())

    @discord.ui.button(label="🏠 В меню", style=discord.ButtonStyle.secondary)
    async def back_menu(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())


class FaqCategorySelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=label[:100], value=key, description=desc[:100], emoji=None)
            for key, label, desc in FAQ_CATEGORIES
            if faq_in_category(key)
        ]
        super().__init__(placeholder="Выберите раздел", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        category = self.values[0]
        await interaction.response.edit_message(embed=faq_category_embed(category), view=FaqCategoryView(category))


class FaqCategoriesView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(FaqCategorySelect())

    @discord.ui.button(label="🏠 В меню", style=discord.ButtonStyle.secondary, row=1)
    async def back_menu(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())


class TicketCategorySelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=label[:100], value=key, description=f"Создать обращение: {label}"[:100])
            for key, label in CATEGORIES
        ]
        super().__init__(placeholder="Выберите тему обращения", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(NewTicketModal(self.values[0]))


class TicketCategoryView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(TicketCategorySelect())

    @discord.ui.button(label="⬅️ Назад", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())


class UserTicketView(discord.ui.View):
    def __init__(self, ticket_id: int):
        super().__init__(timeout=600)
        self.ticket_id = ticket_id
        row = get_ticket(ticket_id)
        if not row or str(row["status"]) != "closed":
            self.add_item(self._reply_button())
        self.add_item(self._list_button())
        self.add_item(self._menu_button())

    def _reply_button(self) -> discord.ui.Button:
        view = self

        class ReplyButton(discord.ui.Button):
            def __init__(self):
                super().__init__(label="✍️ Дополнить", style=discord.ButtonStyle.primary)

            async def callback(self, interaction: discord.Interaction) -> None:
                await interaction.response.send_modal(UserReplyModal(view.ticket_id))

        return ReplyButton()

    def _list_button(self) -> discord.ui.Button:
        class ListButton(discord.ui.Button):
            def __init__(self):
                super().__init__(label="📋 Мои обращения", style=discord.ButtonStyle.secondary)

        async def callback(self, interaction: discord.Interaction) -> None:
            await show_my_tickets(interaction, use_edit=interaction.guild is None and interaction.message is not None)

        return ListButton()

    def _menu_button(self) -> discord.ui.Button:
        class MenuButton(discord.ui.Button):
            def __init__(self):
                super().__init__(label="🏠 В меню", style=discord.ButtonStyle.secondary)

            async def callback(self, interaction: discord.Interaction) -> None:
                await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())

        return MenuButton()


class AdminTicketView(discord.ui.View):
    def __init__(self, ticket_id: int):
        super().__init__(timeout=None)
        self.ticket_id = ticket_id
        row = get_ticket(ticket_id)
        if row and str(row["status"]) != "closed":
            self.add_item(self._reply())
            self.add_item(self._close())
        self.add_item(self._thread())

    def _reply(self) -> discord.ui.Button:
        ticket_id = self.ticket_id

        class Reply(discord.ui.Button):
            def __init__(self):
                super().__init__(label="💬 Ответить", style=discord.ButtonStyle.primary)

            async def callback(self, interaction: discord.Interaction) -> None:
                if not is_support_member(interaction.user, interaction.guild):
                    await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
                    return
                await interaction.response.send_modal(AdminReplyModal(ticket_id))

        return Reply()

    def _close(self) -> discord.ui.Button:
        ticket_id = self.ticket_id

        class Close(discord.ui.Button):
            def __init__(self):
                super().__init__(label="🔒 Закрыть", style=discord.ButtonStyle.danger)

            async def callback(self, interaction: discord.Interaction) -> None:
                if not is_support_member(interaction.user, interaction.guild):
                    await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
                    return
                row = get_ticket(ticket_id)
                if not row:
                    await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
                    return
                if str(row["status"]) == "closed":
                    await interaction.response.send_message("Обращение уже закрыто.", ephemeral=True)
                    return
                add_message(ticket_id, "system", "Обращение закрыто администратором.")
                update_ticket(ticket_id, "closed")
                await send_closed_to_user(row)
                embed = build_ticket_embed(get_ticket(ticket_id), get_messages(ticket_id), admin_view=True)
                await interaction.response.edit_message(embed=embed, view=AdminTicketView(ticket_id))
                await interaction.followup.send(f"Обращение #{ticket_id} закрыто.", ephemeral=True)

        return Close()

    def _thread(self) -> discord.ui.Button:
        ticket_id = self.ticket_id

        class Thread(discord.ui.Button):
            def __init__(self):
                super().__init__(label="📂 Открыть переписку", style=discord.ButtonStyle.secondary)

            async def callback(self, interaction: discord.Interaction) -> None:
                if not is_support_member(interaction.user, interaction.guild):
                    await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
                    return
                row = get_ticket(ticket_id)
                if not row:
                    await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
                    return
                embed = build_ticket_embed(row, get_messages(ticket_id), admin_view=True)
                await interaction.response.send_message(embed=embed, view=AdminThreadView(ticket_id), ephemeral=True)

        return Thread()


class AdminThreadView(discord.ui.View):
    def __init__(self, ticket_id: int):
        super().__init__(timeout=600)
        self.ticket_id = ticket_id
        row = get_ticket(ticket_id)
        if row and str(row["status"]) != "closed":
            self.add_item(self._reply())
            self.add_item(self._close())

    def _reply(self) -> discord.ui.Button:
        ticket_id = self.ticket_id

        class Reply(discord.ui.Button):
            def __init__(self):
                super().__init__(label="💬 Ответить", style=discord.ButtonStyle.primary)

            async def callback(self, interaction: discord.Interaction) -> None:
                if not is_support_member(interaction.user, interaction.guild):
                    await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
                    return
                await interaction.response.send_modal(AdminReplyModal(ticket_id))

        return Reply()

    def _close(self) -> discord.ui.Button:
        ticket_id = self.ticket_id

        class Close(discord.ui.Button):
            def __init__(self):
                super().__init__(label="🔒 Закрыть", style=discord.ButtonStyle.danger)

            async def callback(self, interaction: discord.Interaction) -> None:
                if not is_support_member(interaction.user, interaction.guild):
                    await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
                    return
                row = get_ticket(ticket_id)
                if not row:
                    await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
                    return
                if str(row["status"]) == "closed":
                    await interaction.response.send_message("Обращение уже закрыто.", ephemeral=True)
                    return
                add_message(ticket_id, "system", "Обращение закрыто администратором.")
                update_ticket(ticket_id, "closed")
                await send_closed_to_user(row)
                embed = build_ticket_embed(get_ticket(ticket_id), get_messages(ticket_id), admin_view=True)
                await interaction.response.edit_message(embed=embed, view=AdminThreadView(ticket_id))

        return Close()


class GuildTicketView(discord.ui.View):
    def __init__(self, ticket_id: int):
        super().__init__(timeout=None)
        self.ticket_id = ticket_id

    @discord.ui.button(label="🔒 Закрыть обращение", style=discord.ButtonStyle.danger)
    async def close_ticket(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        ticket = get_ticket(self.ticket_id)
        if not ticket:
            await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
            return
        if str(ticket["status"]) == "closed":
            await interaction.response.send_message("Обращение уже закрыто.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        channel = interaction.channel
        update_ticket(self.ticket_id, "closed")
        add_message(self.ticket_id, "system", f"Обращение закрыто: {interaction.user.name}")
        config = get_guild_config(guild.id) if guild is not None else None
        try:
            if guild is not None and isinstance(channel, discord.TextChannel):
                member = guild.get_member(int(ticket["user_id"]))
                if member is not None:
                    await channel.set_permissions(member, view_channel=False, send_messages=False)
                archive = await ensure_ticket_category(guild, "archive")
                new_name = channel.name if channel.name.startswith("closed-") else f"closed-{channel.name}"[:100]
                await channel.edit(category=archive, name=new_name[:100], reason="Обращение закрыто")
                await channel.send(embed=discord.Embed(title=f"🔒 Обращение #{self.ticket_id} закрыто", description=f"Закрыл: {interaction.user.mention}\nКанал перенесён в архив.", color=0x555555))
            if interaction.message is not None:
                try:
                    await interaction.message.edit(view=None)
                except Exception:  # noqa: BLE001
                    pass
        except discord.Forbidden:
            pass
        except Exception as exc:  # noqa: BLE001
            print(f"[discord] Ошибка закрытия обращения: {type(exc).__name__}", flush=True)
        await send_log(
            guild,
            f"🔒 Обращение #{self.ticket_id} закрыто",
            f"Закрыл: {interaction.user.mention} ({interaction.user.name})\nКанал: {getattr(channel, 'mention', '—')}",
        )
        await interaction.followup.send("Обращение закрыто и перенесено в архив.", ephemeral=True)


class UserTicketsSelect(discord.ui.Select):
    def __init__(self, rows: list[sqlite3.Row]):
        options = []
        for row in rows[:25]:
            preview = str(row["text"] or "").replace("\n", " ").strip()
            options.append(discord.SelectOption(
                label=f"#{row['id']} · {status_label(str(row['status']))} · {row['category'] or 'Другое'}"[:100],
                value=str(row["id"]),
                description=preview[:90] or "Без текста",
            ))
        super().__init__(placeholder="Выберите обращение", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        ticket_id = int(self.values[0])
        ticket = get_ticket(ticket_id)
        if not ticket or int(ticket["user_id"]) != int(interaction.user.id):
            await interaction.response.defer()
            return
        embed = build_ticket_embed(ticket, get_messages(ticket_id))
        await interaction.response.edit_message(embed=embed, view=UserTicketView(ticket_id))


class UserTicketsView(discord.ui.View):
    def __init__(self, rows: list[sqlite3.Row]):
        super().__init__(timeout=600)
        self.add_item(UserTicketsSelect(rows))
        self.add_item(self._new())
        self.add_item(self._menu())

    def _new(self) -> discord.ui.Button:
        class New(discord.ui.Button):
            def __init__(self):
                super().__init__(label="✉️ Новое обращение", style=discord.ButtonStyle.primary)

            async def callback(self, interaction: discord.Interaction) -> None:
                embed = discord.Embed(title="✉️ Новое обращение", description="Выберите тему вопроса:", color=COLOR)
                await interaction.response.edit_message(embed=embed, view=TicketCategoryView())

        return New()

    def _menu(self) -> discord.ui.Button:
        class Menu(discord.ui.Button):
            def __init__(self):
                super().__init__(label="🏠 В меню", style=discord.ButtonStyle.secondary)

            async def callback(self, interaction: discord.Interaction) -> None:
                await interaction.response.edit_message(embed=panel_embed(), view=SupportPanelView())

        return Menu()


class AdminTicketsSelect(discord.ui.Select):
    def __init__(self, rows: list[sqlite3.Row]):
        options = []
        for row in rows[:25]:
            username = clip(row["username"] or "пользователь", 20)
            options.append(discord.SelectOption(
                label=f"{status_icon(str(row['status']))} #{row['id']} · {category_icon(str(row['category'] or ''))} · {username}"[:100],
                value=str(row["id"]),
                description=status_label(str(row["status"])),
            ))
        super().__init__(placeholder="Открыть обращение", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        if not is_support_member(interaction.user, interaction.guild):
            await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
            return
        ticket_id = int(self.values[0])
        ticket = get_ticket(ticket_id)
        if not ticket:
            await interaction.response.defer()
            return
        embed = build_ticket_embed(ticket, get_messages(ticket_id), admin_view=True)
        await interaction.response.edit_message(embed=embed, view=AdminThreadView(ticket_id))


class AdminTicketsView(discord.ui.View):
    def __init__(self, rows: list[sqlite3.Row]):
        super().__init__(timeout=600)
        self.add_item(AdminTicketsSelect(rows))


# ------------------------------------------------------------------ панель / действия
class SupportPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(
            label="Скачать лаунчер",
            url=INSTALLER_URL,
            style=discord.ButtonStyle.link,
            row=1,
        ))

    @discord.ui.button(label="Частые вопросы", style=discord.ButtonStyle.secondary, custom_id="support_panel_faq")
    async def faq(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        if interaction.guild is None and interaction.message is not None:
            await interaction.response.edit_message(embed=faq_menu_embed(), view=FaqCategoriesView())
        else:
            await interaction.response.send_message(embed=faq_menu_embed(), view=FaqCategoriesView(), ephemeral=True)

    @discord.ui.button(label="Создать обращение", style=discord.ButtonStyle.primary, custom_id="support_panel_new")
    async def new_ticket(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        embed = discord.Embed(title="Новое обращение", description="Выберите тему вопроса — так поддержка быстрее сориентируется:", color=COLOR)
        if interaction.guild is None and interaction.message is not None:
            await interaction.response.edit_message(embed=embed, view=TicketCategoryView())
        else:
            await interaction.response.send_message(embed=embed, view=TicketCategoryView(), ephemeral=True)

    @discord.ui.button(label="Мои обращения", style=discord.ButtonStyle.secondary, custom_id="support_panel_list")
    async def my_tickets(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await show_my_tickets(interaction, use_edit=interaction.guild is None and interaction.message is not None)


async def show_my_tickets(interaction: discord.Interaction, *, use_edit: bool = False) -> None:
    rows = get_user_tickets(int(interaction.user.id))
    ephemeral = interaction.guild is not None
    if not rows:
        embed = discord.Embed(title="Мои обращения", description="У вас пока нет обращений.", color=COLOR)
        if use_edit and interaction.message is not None:
            await interaction.response.edit_message(embed=embed, view=TicketCategoryView())
        else:
            await interaction.response.send_message(embed=embed, view=TicketCategoryView(), ephemeral=ephemeral)
        return
    embed = discord.Embed(
        title="Мои обращения",
        description=f"Всего обращений: **{len(rows)}**\nВыберите обращение в списке, чтобы открыть переписку.",
        color=COLOR,
    )
    if use_edit and interaction.message is not None:
        await interaction.response.edit_message(embed=embed, view=UserTicketsView(rows))
    else:
        await interaction.response.send_message(embed=embed, view=UserTicketsView(rows), ephemeral=ephemeral)


async def notify_admin_new_ticket(ticket: sqlite3.Row | None) -> None:
    if not ticket or not ADMIN_USER_ID:
        return
    try:
        admin = bot.get_user(ADMIN_USER_ID) or await bot.fetch_user(ADMIN_USER_ID)
        embed = build_ticket_embed(ticket, get_messages(int(ticket["id"])), admin_view=True, title=f"🆕 Новое обращение #{ticket['id']}")
        await admin.send(embed=embed, view=AdminTicketView(int(ticket["id"])))
    except Exception as exc:  # noqa: BLE001
        print(f"[discord] Не удалось уведомить администратора: {type(exc).__name__}", flush=True)


async def notify_admin_user_message(ticket_id: int, username: str, text: str) -> None:
    if not ADMIN_USER_ID:
        return
    try:
        admin = bot.get_user(ADMIN_USER_ID) or await bot.fetch_user(ADMIN_USER_ID)
        embed = discord.Embed(
            title=f"💬 Сообщение по обращению #{ticket_id}",
            description=f"**От:** {username}\n\n{text[:3900]}",
            color=COLOR,
        )
        await admin.send(embed=embed, view=AdminTicketView(ticket_id))
    except Exception as exc:  # noqa: BLE001
        print(f"[discord] Не удалось уведомить администратора: {type(exc).__name__}", flush=True)


async def send_answer_to_user(ticket: sqlite3.Row, answer_text: str) -> bool:
    ticket_id = int(ticket["id"])
    embed = answer_embed(ticket_id, answer_text)
    user = bot.get_user(int(ticket["user_id"]))
    if user is None:
        try:
            user = await bot.fetch_user(int(ticket["user_id"]))
        except Exception:  # noqa: BLE001
            user = None
    if user is not None:
        try:
            await user.send(embed=embed, view=UserTicketView(ticket_id))
            return True
        except discord.Forbidden:
            pass
        except Exception as exc:  # noqa: BLE001
            print(f"[discord] Ошибка отправки ЛС: {type(exc).__name__}", flush=True)
    channel_id = int(ticket["channel_id"] or 0)
    if channel_id:
        channel = bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await bot.fetch_channel(channel_id)
            except Exception:  # noqa: BLE001
                channel = None
        if channel is not None and hasattr(channel, "send"):
            try:
                await channel.send(content=f"<@{ticket['user_id']}>", embed=embed, view=UserTicketView(ticket_id))
                return True
            except Exception as exc:  # noqa: BLE001
                print(f"[discord] Ошибка отправки в канал: {type(exc).__name__}", flush=True)
    return False


async def send_closed_to_user(ticket: sqlite3.Row) -> None:
    ticket_id = int(ticket["id"])
    embed = closed_embed(ticket_id)
    user = bot.get_user(int(ticket["user_id"]))
    if user is None:
        try:
            user = await bot.fetch_user(int(ticket["user_id"]))
        except Exception:  # noqa: BLE001
            user = None
    if user is not None:
        try:
            await user.send(embed=embed, view=SupportPanelView())
            return
        except Exception:  # noqa: BLE001
            pass
    channel_id = int(ticket["channel_id"] or 0)
    if channel_id:
        channel = bot.get_channel(channel_id)
        if channel is not None and hasattr(channel, "send"):
            try:
                await channel.send(content=f"<@{ticket['user_id']}>", embed=embed)
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------------------------ голосовые комнаты
_pending_temp_channels: set[int] = set()
_temp_channel_recent: dict[int, float] = {}
_TEMP_CHANNEL_GRACE_SECONDS = 10.0


def sanitize_voice_nickname(name: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(name or ""))
    cleaned = re.sub(r"[\^`*_~|<>\\/\[\]{}#@]+", " ", cleaned)
    cleaned = cleaned.replace("•", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -+")
    return cleaned or "Участник"


def temp_voice_room_name(member: discord.Member) -> str:
    raw = getattr(member, "display_name", "") or getattr(member, "name", "")
    base = sanitize_voice_nickname(raw)
    prefix = f"{VOICE_TEMP_PREFIX} • "
    max_base = max(VOICE_TEMP_MAX_NAME - len(prefix), 1)
    if len(base) > max_base:
        base = base[:max_base].strip(" -+•") or "Участник"
    return f"{prefix}{base}"[:VOICE_TEMP_MAX_NAME]


def is_temp_voice_channel(channel: Any) -> bool:
    return (
        isinstance(channel, discord.VoiceChannel)
        and str(getattr(channel, "name", "")).startswith(VOICE_TEMP_PREFIX)
    )


def is_voice_gateway(channel: Any) -> bool:
    if not isinstance(channel, discord.VoiceChannel):
        return False
    name = str(getattr(channel, "name", "")).lower()
    if "создать" not in name:
        return False
    if "комнат" in name:
        return True
    category = getattr(channel, "category", None)
    return bool(category is not None and "голос" in str(category.name).lower())


def find_voice_gateway(guild: discord.Guild) -> discord.VoiceChannel | None:
    candidates = [ch for ch in guild.voice_channels if is_voice_gateway(ch)]
    if not candidates:
        return None
    for channel in candidates:
        category = channel.category
        if category is not None and "голос" in str(category.name).lower():
            return channel
    return candidates[0]


async def delete_temp_voice_room(channel: Any, reason: str = "Временная комната пуста") -> None:
    channel_id = int(getattr(channel, "id", 0) or 0)
    try:
        await channel.delete(reason=reason)
    except discord.NotFound:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось удалить временную голосовую комнату %s (%s)", getattr(channel, "name", "?"), channel_id)
    finally:
        _temp_channel_recent.pop(channel_id, None)


async def create_temp_voice_room(member: discord.Member, gateway: discord.VoiceChannel) -> discord.VoiceChannel | None:
    guild = member.guild
    overwrites: dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True),
        member: discord.PermissionOverwrite(
            view_channel=True, connect=True, speak=True,
            manage_channels=True,
        ),
    }
    me = guild.me
    if me is not None:
        overwrites[me] = discord.PermissionOverwrite(
            view_channel=True, connect=True, speak=True, move_members=True, manage_channels=True,
        )
    return await guild.create_voice_channel(
        temp_voice_room_name(member),
        category=gateway.category,
        overwrites=overwrites,
        user_limit=VOICE_TEMP_LIMIT,
        reason=f"Временная голосовая комната для {member}",
    )


async def handle_voice_gateway_join(member: discord.Member, gateway: discord.VoiceChannel) -> None:
    guild = member.guild
    me = guild.me
    if me is None or not me.guild_permissions.manage_channels:
        logger.warning("Нет права «Управление каналами» — не могу создать комнату для %s", member)
        return
    room: discord.VoiceChannel | None = None
    try:
        room = await create_temp_voice_room(member, gateway)
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось создать временную голосовую комнату для %s", member)
        return
    _pending_temp_channels.add(room.id)
    _temp_channel_recent[room.id] = time.monotonic()
    try:
        voice_state = getattr(member, "voice", None)
        current_channel = getattr(voice_state, "channel", None) if voice_state is not None else None
        if current_channel is None or not is_voice_gateway(current_channel):
            logger.info("Участник %s уже покинул шлюз — удаляю созданную комнату %s", member, room.name)
            await delete_temp_voice_room(room, reason="Участник покинул шлюз до перемещения")
            return
        await member.move_to(room, reason="Перемещение в созданную голосовую комнату")
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось переместить %s в комнату %s — удаляю её", member, room.name)
        await delete_temp_voice_room(room, reason="Не удалось переместить участника")
    finally:
        _pending_temp_channels.discard(room.id)


async def cleanup_empty_temp_rooms(guild: discord.Guild, *, only_channel: discord.VoiceChannel | None = None) -> None:
    now = time.monotonic()
    channels = [only_channel] if only_channel is not None else list(guild.voice_channels)
    for channel in channels:
        if channel is None or not is_temp_voice_channel(channel):
            continue
        if channel.id in _pending_temp_channels:
            continue
        if now - _temp_channel_recent.get(channel.id, -_TEMP_CHANNEL_GRACE_SECONDS) < _TEMP_CHANNEL_GRACE_SECONDS:
            continue
        try:
            if len(channel.members) == 0:
                await delete_temp_voice_room(channel, reason="Пустая временная комната")
        except Exception:  # noqa: BLE001
            logger.exception("Ошибка проверки временной комнаты %s (%s)", channel.name, channel.id)


# ------------------------------------------------------------------ бот и команды
intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)


@bot.event
async def on_ready() -> None:
    print(f"[discord] Бот запущен: {bot.user}", flush=True)


@bot.event
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
    try:
        if member.bot:
            return
        if before.channel == after.channel:
            return
        if after.channel is not None and is_voice_gateway(after.channel):
            await handle_voice_gateway_join(member, after.channel)
        guild = member.guild
        if before.channel is not None and is_temp_voice_channel(before.channel):
            await cleanup_empty_temp_rooms(guild, only_channel=before.channel)
        if before.channel is not None:
            await cleanup_empty_temp_rooms(guild)
    except Exception:  # noqa: BLE001
        logger.exception("Ошибка обработки голосового состояния участника %s", getattr(member, "id", "?"))


async def setup_hook() -> None:
    bot.add_view(SupportPanelView())
    await bot.tree.sync()
    print("[discord] Глобальные команды синхронизированы (DM + user install)", flush=True)
    if GUILD_ID:
        guild = discord.Object(id=GUILD_ID)
        bot.tree.clear_commands(guild=guild)
        await bot.tree.sync(guild=guild)
        print(f"[discord] Старые серверные команды очищены для {GUILD_ID}", flush=True)


bot.setup_hook = setup_hook


async def _send_dm_panel(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(
        embed=panel_embed(),
        view=SupportPanelView(),
        ephemeral=interaction.guild is not None,
    )


@bot.tree.command(name="start", description="Открыть меню поддержки MiniLauncher")
@allow_dm_and_user_install
async def start_command(interaction: discord.Interaction) -> None:
    await _send_dm_panel(interaction)


@bot.tree.command(name="support", description="Открыть меню поддержки MiniLauncher")
@allow_dm_and_user_install
async def support_command(interaction: discord.Interaction) -> None:
    await _send_dm_panel(interaction)


@bot.tree.command(name="help", description="Помощь по командам и возможностям бота")
@allow_dm_and_user_install
async def help_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(
        title="Помощь",
        description=(
            "Бот поддержки **МиниЛаунчера** работает в личных сообщениях.\n\n"
            "`/start` или `/support` — главное меню\n"
            "`/faq` — частые вопросы\n"
            "`/download` — установщик лаунчера\n"
            "`/bug` — создать обращение\n"
            "`/status` — мои обращения\n\n"
            "Для администратора: `/tickets`, `/answer`, `/close`."
        ),
        color=COLOR,
    )
    await interaction.response.send_message(
        embed=embed,
        view=SupportPanelView(),
        ephemeral=interaction.guild is not None,
    )


@bot.tree.command(name="faq", description="Частые вопросы о МиниЛаунчере")
@allow_dm_and_user_install
async def faq_command(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(
        embed=faq_menu_embed(),
        view=FaqCategoriesView(),
        ephemeral=interaction.guild is not None,
    )


@bot.tree.command(name="download", description="Скачать установщик MiniLauncher")
@allow_dm_and_user_install
async def download_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(
        title="Установщик MiniLauncher",
        description=f"Скачайте установщик по кнопке ниже.\n\n{INSTALLER_URL}",
        color=COLOR,
    )
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(
        label="Скачать установщик",
        url=INSTALLER_URL,
        style=discord.ButtonStyle.link,
    ))
    await interaction.response.send_message(
        embed=embed,
        view=view,
        ephemeral=interaction.guild is not None,
    )


@bot.tree.command(name="bug", description="Создать обращение в поддержку")
@allow_dm_and_user_install
async def bug_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(
        title="Новое обращение",
        description="Выберите тему вопроса — так поддержка быстрее сориентируется:",
        color=COLOR,
    )
    await interaction.response.send_message(
        embed=embed,
        view=TicketCategoryView(),
        ephemeral=interaction.guild is not None,
    )


@bot.tree.command(name="status", description="Мои обращения в поддержку")
@allow_dm_and_user_install
async def status_command(interaction: discord.Interaction) -> None:
    await show_my_tickets(interaction)


@bot.tree.command(name="tickets", description="Последние обращения (администратор)")
@allow_dm_and_user_install
async def tickets_command(interaction: discord.Interaction) -> None:
    if not is_support_member(interaction.user, interaction.guild):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    rows = get_recent_tickets(25)
    stats = get_ticket_stats()
    if not rows:
        embed = discord.Embed(title="📋 Обращения", description="Обращений пока нет.", color=COLOR)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    summary = (
        f"🟡 Ожидают ответа: **{stats.get('open', 0)}**\n"
        f"🟢 Есть ответ: **{stats.get('answered', 0)}**\n"
        f"⚫ Закрыто: **{stats.get('closed', 0)}**"
    )
    if interaction.guild is not None and get_guild_config(interaction.guild.id):
        embed = discord.Embed(title="📋 Обращения", description=summary, color=COLOR)
        active = [r for r in rows if str(r["status"]) != "closed" and int(r["channel_id"] or 0)]
        closed = [r for r in rows if str(r["status"]) == "closed" and int(r["channel_id"] or 0)]
        if active:
            lines = [
                f"{status_icon(str(r['status']))} <#{r['channel_id']}> · **#{r['id']}** · {clip(r['category'] or '📌 Другое', 30)} · {clip(r['username'], 18)}"
                for r in active[:12]
            ]
            embed.add_field(name="Активные", value="\n".join(lines)[:1024], inline=False)
        else:
            embed.add_field(name="Активные", value="Открытых обращений нет.", inline=False)
        if closed:
            lines = [f"⚫ <#{r['channel_id']}> · #{r['id']}" for r in closed[:8]]
            embed.add_field(name="Закрытые", value="\n".join(lines)[:1024], inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    embed = discord.Embed(title="📋 Обращения", description=summary + "\n\nВыберите обращение в списке, чтобы открыть переписку.", color=COLOR)
    await interaction.response.send_message(embed=embed, view=AdminTicketsView(rows), ephemeral=True)


@bot.tree.command(name="answer", description="Ответить на обращение (администратор)")
@allow_dm_and_user_install
@app_commands.describe(ticket_id="Номер обращения", text="Текст ответа")
async def answer_command(interaction: discord.Interaction, ticket_id: int, text: str) -> None:
    if not is_support_member(interaction.user, interaction.guild):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    ticket = get_ticket(ticket_id)
    if not ticket:
        await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
        return
    if str(ticket["status"]) == "closed":
        await interaction.response.send_message("Обращение уже закрыто.", ephemeral=True)
        return
    answer = text.strip()[:MAX_TEXT]
    if not answer:
        await interaction.response.send_message("Текст ответа пуст.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    add_message(ticket_id, "admin", answer)
    update_ticket(ticket_id, "answered")
    ok = await send_answer_to_user(ticket, answer)
    msg = f"✅ Ответ по обращению #{ticket_id} отправлен." if ok else "⚠️ Ответ сохранён, но ЛС пользователю не доставлены."
    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name="close", description="Закрыть обращение (администратор)")
@allow_dm_and_user_install
@app_commands.describe(ticket_id="Номер обращения")
async def close_command(interaction: discord.Interaction, ticket_id: int) -> None:
    if not is_support_member(interaction.user, interaction.guild):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    ticket = get_ticket(ticket_id)
    if not ticket:
        await interaction.response.send_message("Обращение не найдено.", ephemeral=True)
        return
    if str(ticket["status"]) == "closed":
        await interaction.response.send_message("Обращение уже закрыто.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    add_message(ticket_id, "system", "Обращение закрыто администратором.")
    update_ticket(ticket_id, "closed")
    await send_closed_to_user(ticket)
    await interaction.followup.send(f"🔒 Обращение #{ticket_id} закрыто.", ephemeral=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    if not TOKEN:
        print("Не задан DISCORD_BOT_TOKEN. Создайте приложение в Discord Developer Portal и заполните .env.", file=sys.stderr)
        return 2
    if not ADMIN_USER_ID:
        print("ВНИМАНИЕ: DISCORD_ADMIN_USER_ID не задан — уведомления администратору отправляться не будут.", file=sys.stderr)
    init_db()
    bot.run(TOKEN)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
