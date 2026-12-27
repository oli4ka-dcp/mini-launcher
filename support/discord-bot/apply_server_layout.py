#!/usr/bin/env python3
"""Сборка и обновление Discord-сервера MiniLauncher Support.

По умолчанию скрипт идемпотентно приводит сервер к единой структуре:
создаёт категории, каналы, роль поддержки, карточки, закрепления и иконку.

С ключом --fresh сервер собирается с нуля: все текущие каналы и категории
удаляются, история обращений в SQLite очищается (перед этим создаётся резервная
копия базы), затем создаётся новая структура.

Запуск:
    python apply_server_layout.py
    python apply_server_layout.py --fresh
"""
from __future__ import annotations

import argparse
import base64
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from layout_spec import (
    ADMIN_USER_ID,
    BOT_USER_ID,
    BOT_ROLE_ID,
    CAT_ARCHIVE,
    CAT_COMMUNITY,
    CAT_STAFF,
    CAT_SUPPORT,
    CAT_TICKETS,
    CAT_WELCOME,
    CH_GUIDE,
    CH_IDEAS,
    CH_LOGS,
    CH_NEWS,
    CH_PANEL,
    CH_RULES,
    COLOR,
    COLOR_OK,
    COMMUNITY_PERMS,
    GUILD_ID,
    INSTALLER_URL,
    LAUNCHER_VERSION,
    P_ADD_REACTIONS,
    P_ATTACH_FILES,
    P_CONNECT,
    P_CREATE_PRIVATE_THREADS,
    P_CREATE_PUBLIC_THREADS,
    P_EMBED_LINKS,
    P_READ_HISTORY,
    P_SEND_MESSAGES,
    P_SPEAK,
    P_STREAM,
    P_VIEW_CHANNEL,
    PRIVATE_DENY,
    READ_ONLY_PERMS,
    REQUIRED_BOT_PERMS,
    SITE_URL,
    STAFF_PERMS,
    STAFF_ROLE_ID,
    STAFF_ROLE_NAME,
    TITLE_GUIDE,
    TITLE_NEWS,
    TITLE_PANEL,
    TITLE_RULES,
)

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
DB_PATH = BASE_DIR / "discord_tickets.db"
ICON_PATH = BASE_DIR / "server-icon.png"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_token() -> str:
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            if key.strip() == "DISCORD_BOT_TOKEN":
                return value.strip().strip('"').strip("'")
    raise RuntimeError("DISCORD_BOT_TOKEN не найден в .env")


SESSION = requests.Session()
SESSION.headers.update({
    "Authorization": f"Bot {load_token()}",
    "Content-Type": "application/json",
    "User-Agent": "MiniLauncherSupportSetup/1.0",
})


def api(method: str, path: str, payload: Any = None, *, ok: tuple[int, ...] = (200, 201, 204)) -> Any:
    url = f"https://discord.com/api/v10{path}"
    for _ in range(4):
        response = SESSION.request(method, url, json=payload, timeout=30)
        if response.status_code == 429:
            try:
                wait = float(response.json().get("retry_after", 1.0))
            except Exception:  # noqa: BLE001
                wait = 1.0
            time.sleep(min(max(wait, 0.5), 10.0))
            continue
        break
    if response.status_code not in ok:
        raise RuntimeError(f"{method} {path}: HTTP {response.status_code} {response.text[:400]}")
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


def log(message: str) -> None:
    print(message, flush=True)


# ------------------------------------------------------------------ права каналов
def overwrites(
    *,
    everyone_allow: int = 0,
    everyone_deny: int = 0,
    staff_allow: int = STAFF_PERMS,
) -> list[dict[str, Any]]:
    return [
        {"id": str(GUILD_ID), "type": 0, "allow": str(everyone_allow), "deny": str(everyone_deny)},
        {"id": str(ADMIN_USER_ID), "type": 1, "allow": str(staff_allow), "deny": "0"},
        {"id": str(BOT_USER_ID), "type": 1, "allow": str(staff_allow), "deny": "0"},
        {"id": str(STAFF_ROLE_ID), "type": 0, "allow": str(staff_allow), "deny": "0"},
    ]


READ_ONLY = overwrites(
    everyone_allow=READ_ONLY_PERMS,
    everyone_deny=P_SEND_MESSAGES | P_CREATE_PUBLIC_THREADS | P_CREATE_PRIVATE_THREADS,
)
COMMUNITY = overwrites(everyone_allow=COMMUNITY_PERMS)
PRIVATE = overwrites(everyone_deny=PRIVATE_DENY)


def embed(
    title: str,
    description: str,
    *,
    fields: list[tuple[str, str, bool]] | None = None,
    footer: str = "",
    color: int = COLOR,
) -> dict[str, Any]:
    value: dict[str, Any] = {"title": title, "description": description, "color": color}
    if fields:
        value["fields"] = [{"name": name, "value": text, "inline": inline} for name, text, inline in fields]
    if footer:
        value["footer"] = {"text": footer}
    return value


# ------------------------------------------------------------------ роль и права
def ensure_staff_role() -> int:
    roles = api("GET", f"/guilds/{GUILD_ID}/roles") or []
    role = next((r for r in roles if str(r["id"]) == str(STAFF_ROLE_ID)), None)
    if role is None:
        role = next((r for r in roles if str(r.get("name", "")).lower() in {"поддержка", "🛠 поддержка"}), None)
    payload = {
        "name": STAFF_ROLE_NAME,
        "color": COLOR,
        "hoist": True,
        "mentionable": False,
        "permissions": str(STAFF_PERMS),
    }
    if role is None:
        role = api("POST", f"/guilds/{GUILD_ID}/roles", payload)
        log(f"Роль поддержки создана: {role['id']}")
    else:
        role = api("PATCH", f"/guilds/{GUILD_ID}/roles/{role['id']}", payload)
        log(f"Роль поддержки обновлена: {role['id']}")
    return int(role["id"])


def check_bot_permissions() -> None:
    me = api("GET", "/users/@me")
    guild_roles = api("GET", f"/guilds/{GUILD_ID}/roles") or []
    member = api("GET", f"/guilds/{GUILD_ID}/members/{BOT_USER_ID}")
    by_id = {str(r["id"]): r for r in guild_roles}
    bits = int((by_id.get(str(GUILD_ID)) or {}).get("permissions", 0))
    for role_id in member.get("roles", []):
        role = by_id.get(str(role_id))
        if role:
            bits |= int(role.get("permissions", 0))
    flag_map = {
        "manage_guild": 1 << 5,
        "manage_channels": 1 << 4,
        "manage_roles": 1 << 28,
        "manage_messages": 1 << 13,
        "pin_messages": 1 << 51,
        "move_members": 1 << 24,
        "view_channel": 1 << 10,
        "send_messages": 1 << 11,
        "embed_links": 1 << 14,
        "attach_files": 1 << 15,
        "read_message_history": 1 << 16,
    }
    missing = [name for name in REQUIRED_BOT_PERMS if not (bits & flag_map[name])]
    if missing:
        log("[warn] у роли бота не хватает прав: " + ", ".join(missing))
    else:
        log(f"Права бота проверены: {me['username']} ({me['id']}) — всё на месте")


# ------------------------------------------------------------------ каналы
def delete_all_channels() -> int:
    channels = api("GET", f"/guilds/{GUILD_ID}/channels") or []
    deleted = 0
    ordered = sorted(channels, key=lambda c: (1 if int(c.get("type", 0)) == 4 else 0, int(c.get("position", 0))))
    for ch in ordered:
        try:
            api("DELETE", f"/channels/{ch['id']}")
            deleted += 1
            label = "категория" if int(ch.get("type", 0)) == 4 else "канал"
            log(f"  удалено: {label} {ch.get('name', ch['id'])}")
        except Exception as exc:  # noqa: BLE001
            log(f"  [warn] не удалось удалить {ch.get('name', ch['id'])}: {exc}")
    return deleted


def create_category(name: str, position: int, perms: list[dict[str, Any]]) -> dict[str, Any]:
    return api("POST", f"/guilds/{GUILD_ID}/channels", {
        "name": name,
        "type": 4,
        "position": position,
        "permission_overwrites": perms,
    })


def create_text(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str) -> dict[str, Any]:
    return api("POST", f"/guilds/{GUILD_ID}/channels", {
        "name": name,
        "type": 0,
        "parent_id": parent_id,
        "position": position,
        "permission_overwrites": perms,
        "topic": topic[:1024],
    })


def create_voice(name: str, parent_id: str, position: int, perms: list[dict[str, Any]]) -> dict[str, Any]:
    return api("POST", f"/guilds/{GUILD_ID}/channels", {
        "name": name,
        "type": 2,
        "parent_id": parent_id,
        "position": position,
        "permission_overwrites": perms,
    })


def find_channel(channels: list[dict[str, Any]], channel_type: int, name: str) -> dict[str, Any] | None:
    for ch in channels:
        if int(ch.get("type", -1)) == channel_type and str(ch.get("name", "")).lower() == name.lower():
            return ch
    return None


def ensure_category(name: str, position: int, perms: list[dict[str, Any]], channels: list[dict[str, Any]]) -> str:
    existing = find_channel(channels, 4, name)
    payload = {"name": name, "position": position, "permission_overwrites": perms}
    if existing:
        updated = api("PATCH", f"/channels/{existing['id']}", payload)
        return str(updated["id"])
    return str(create_category(name, position, perms)["id"])


def ensure_text(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str, channels: list[dict[str, Any]]) -> str:
    existing = find_channel(channels, 0, name)
    payload = {
        "name": name,
        "parent_id": parent_id,
        "position": position,
        "permission_overwrites": perms,
        "topic": topic[:1024],
    }
    if existing:
        updated = api("PATCH", f"/channels/{existing['id']}", payload)
        return str(updated["id"])
    return str(create_text(name, parent_id, position, perms, topic)["id"])


def create_forum(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str) -> dict[str, Any]:
    return api("POST", f"/guilds/{GUILD_ID}/channels", {
        "name": name,
        "type": 15,
        "parent_id": parent_id,
        "position": position,
        "permission_overwrites": perms,
        "topic": topic[:1024],
    })


def ensure_forum(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str, channels: list[dict[str, Any]]) -> str:
    existing = find_channel(channels, 15, name)
    payload = {
        "name": name,
        "parent_id": parent_id,
        "position": position,
        "permission_overwrites": perms,
        "topic": topic[:1024],
    }
    if existing:
        updated = api("PATCH", f"/channels/{existing['id']}", payload)
        return str(updated["id"])
    return str(create_forum(name, parent_id, position, perms, topic)["id"])


def ensure_voice(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], channels: list[dict[str, Any]]) -> str:
    existing = find_channel(channels, 2, name)
    payload = {"name": name, "parent_id": parent_id, "position": position, "permission_overwrites": perms}
    if existing:
        updated = api("PATCH", f"/channels/{existing['id']}", payload)
        return str(updated["id"])
    return str(create_voice(name, parent_id, position, perms)["id"])


def delete_extras(keep_ids: set[str]) -> int:
    channels = api("GET", f"/guilds/{GUILD_ID}/channels") or []
    protected_parents = {
        str(ch["id"]) for ch in channels
        if int(ch.get("type", 0)) == 4 and str(ch.get("name", "")) in {CAT_TICKETS, CAT_ARCHIVE}
    }
    deleted = 0
    ordered = sorted(channels, key=lambda c: (1 if int(c.get("type", 0)) == 4 else 0, int(c.get("position", 0))))
    for ch in ordered:
        if str(ch["id"]) in keep_ids or str(ch.get("parent_id") or "") in protected_parents:
            continue
        try:
            api("DELETE", f"/channels/{ch['id']}")
            deleted += 1
        except Exception as exc:  # noqa: BLE001
            log(f"  [warn] не удалось удалить лишний канал {ch.get('name', ch['id'])}: {exc}")
    return deleted


# ------------------------------------------------------------------ сообщения
def upsert_card(channel_id: str, title: str, payload: dict[str, Any]) -> str:
    try:
        history = api("GET", f"/channels/{channel_id}/messages?limit=100") or []
    except Exception:  # noqa: BLE001
        history = []
    existing_id = None
    for msg in history:
        if str((msg.get("author") or {}).get("id", "")) != str(BOT_USER_ID):
            continue
        for emb in msg.get("embeds") or []:
            if str(emb.get("title", "")) == title:
                existing_id = str(msg["id"])
                break
        if existing_id:
            break
    if existing_id:
        api("PATCH", f"/channels/{channel_id}/messages/{existing_id}", payload)
        return existing_id
    sent = api("POST", f"/channels/{channel_id}/messages", payload)
    return str(sent["id"])


def pin_message(channel_id: str, message_id: str) -> None:
    try:
        api("PUT", f"/channels/{channel_id}/pins/{message_id}", None, ok=(200, 201, 204))
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] не удалось закрепить сообщение в <#{channel_id}>: {exc}")


# ------------------------------------------------------------------ база данных
def ensure_db_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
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
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            sender TEXT NOT NULL DEFAULT 'user',
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_discord_messages_ticket ON messages(ticket_id, id)")
    conn.execute("""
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
    """)


def backup_db() -> Path | None:
    if not DB_PATH.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = DB_PATH.with_name(f"discord_tickets.db.bak-{stamp}")
    shutil.copy2(DB_PATH, backup)
    return backup


def save_config(config: dict[str, int], *, fresh: bool, backup: Path | None) -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_db_schema(conn)
        if fresh:
            conn.execute("DELETE FROM messages")
            conn.execute("DELETE FROM tickets")
            conn.execute("DELETE FROM guild_config")
            conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('messages', 'tickets')")
        conn.execute(
            """
            INSERT OR REPLACE INTO guild_config (
                guild_id, support_channel_id, rules_channel_id, tickets_category_id,
                archive_category_id, log_channel_id, staff_role_id,
                panel_message_id, rules_message_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                GUILD_ID,
                config["support_channel_id"],
                config["rules_channel_id"],
                config["tickets_category_id"],
                config["archive_category_id"],
                config["log_channel_id"],
                config["staff_role_id"],
                config["panel_message_id"],
                config["rules_message_id"],
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    if backup is not None:
        log(f"Резервная копия базы: {backup.name}")


# ------------------------------------------------------------------ основная сборка
def build(fresh: bool) -> None:
    check_bot_permissions()
    staff_role_id = ensure_staff_role()

    if fresh:
        log("Пересборка с нуля: удаляю все старые каналы и категории...")
        removed = delete_all_channels()
        log(f"Удалено каналов и категорий: {removed}")
        channels: list[dict[str, Any]] = []
    else:
        channels = api("GET", f"/guilds/{GUILD_ID}/channels") or []

    # 1. Категории: 3 публичные + скрытая для команды; обращения и архив создаются ботом по мере необходимости
    welcome_cat = ensure_category(CAT_WELCOME, 0, READ_ONLY, channels)
    community_cat = ensure_category(CAT_COMMUNITY, 1, COMMUNITY, channels)
    support_cat = ensure_category(CAT_SUPPORT, 2, READ_ONLY, channels)
    staff_cat = ensure_category(CAT_STAFF, 3, PRIVATE, channels)
    existing_tickets_cat = find_channel(channels, 4, CAT_TICKETS)
    existing_archive_cat = find_channel(channels, 4, CAT_ARCHIVE)

    # 2. Каналы: правила, новости, установка, идеи (форум), поддержка и логи
    rules_ch = ensure_text(CH_RULES, welcome_cat, 0, READ_ONLY, "Правила сервера и полезные ссылки", channels)
    news_ch = ensure_text(CH_NEWS, welcome_cat, 1, READ_ONLY, "Обновления Мини-Лаунчера и жизнь сервера", channels)
    guide_ch = ensure_text(CH_GUIDE, welcome_cat, 2, READ_ONLY, "Установка и файлы лаунчера", channels)
    ideas_ch = ensure_forum(CH_IDEAS, community_cat, 0, COMMUNITY, "Идеи и предложения по улучшению Мини-Лаунчера", channels)
    support_ch = ensure_text(CH_PANEL, support_cat, 0, READ_ONLY, "Частые вопросы и обращения в поддержку MiniLauncher", channels)
    log_ch = ensure_text(CH_LOGS, staff_cat, 0, PRIVATE, "Журнал обращений и действий поддержки", channels)

    keep_ids = {
        welcome_cat, community_cat, support_cat, staff_cat,
        rules_ch, news_ch, guide_ch, ideas_ch, support_ch, log_ch,
    }
    if existing_tickets_cat:
        keep_ids.add(str(existing_tickets_cat["id"]))
    if existing_archive_cat:
        keep_ids.add(str(existing_archive_cat["id"]))
    if not fresh:
        removed = delete_extras(keep_ids)
        log(f"Удалено лишних каналов и категорий: {removed}")

    # 3. Порядок
    order_positions = [
        (welcome_cat, 0), (community_cat, 1), (support_cat, 2), (staff_cat, 3),
        (rules_ch, 0), (news_ch, 1), (guide_ch, 2),
        (ideas_ch, 0), (support_ch, 0), (log_ch, 0),
    ]
    if existing_tickets_cat:
        order_positions.append((str(existing_tickets_cat["id"]), 4))
    if existing_archive_cat:
        order_positions.append((str(existing_archive_cat["id"]), 5))
    try:
        api("PATCH", f"/guilds/{GUILD_ID}/channels", [{"id": cid, "position": pos} for cid, pos in order_positions])
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] не удалось выставить порядок каналов: {exc}")

    # 4. Минималистичные карточки и закрепления
    news_embed = embed(
        TITLE_NEWS,
        f"Официальное сообщество и поддержка Мини-Лаунчера.\n\n"
        f"Правила — <#{rules_ch}>\n"
        f"Установка — <#{guide_ch}>\n"
        f"Идеи — <#{ideas_ch}>\n"
        f"Поддержка — <#{support_ch}>\n\n"
        f"Версия: {LAUNCHER_VERSION}\n"
        f"Сайт: {SITE_URL}",
        footer="MiniLauncher",
    )
    news_msg = upsert_card(news_ch, TITLE_NEWS, {"embeds": [news_embed]})
    pin_message(news_ch, news_msg)

    rules_embed = embed(
        TITLE_RULES,
        "1. Уважение: без оскорблений, травли и токсичного поведения.\n"
        "2. Тематика: пишите в подходящих каналах, без спама и рекламы.\n"
        "3. Безопасность: не отправляйте пароли, коды входа и платёжные данные.\n"
        "4. Контент: без NSFW, шок-контента и запрещённых материалов.\n"
        f"5. Поддержка: опишите проблему подробно и приложите лог из `%APPDATA%\\MiniLauncher\\logs`; обращения — в <#{support_ch}>.\n"
        "6. Модерация: спорные ситуации решайте в личных сообщениях с администрацией.",
        footer="MiniLauncher",
    )
    rules_msg = upsert_card(rules_ch, TITLE_RULES, {"embeds": [rules_embed]})
    pin_message(rules_ch, rules_msg)

    guide_embed = embed(
        TITLE_GUIDE,
        f"1. Скачайте установщик: {INSTALLER_URL}\n"
        "2. Запустите установщик и следуйте подсказкам. Нужны Windows 10/11 и WebView2.\n"
        "3. Откройте «Инстансы» → «Новый инстанс», выберите версию Minecraft, загрузчик и память → «Создать инстанс».\n"
        "4. Нажмите «Играть». Моды, ресурспаки и шейдеры подключаются из «Каталога».\n\n"
        f"Если что-то не работает — создайте обращение в <#{support_ch}> и приложите последние строки лога из `%APPDATA%\\MiniLauncher\\logs`.",
        footer="MiniLauncher",
    )
    guide_msg = upsert_card(guide_ch, TITLE_GUIDE, {"embeds": [guide_embed]})
    pin_message(guide_ch, guide_msg)

    panel_embed = embed(
        TITLE_PANEL,
        "Нужна помощь с лаунчером? Выберите действие ниже.\n\n"
        "Никогда не отправляйте пароль Microsoft, коды входа и платёжные данные.",
        footer="MiniLauncher",
    )
    panel_components = [{
        "type": 1,
        "components": [
            {"type": 2, "style": 2, "label": "Частые вопросы", "custom_id": "support_panel_faq"},
            {"type": 2, "style": 1, "label": "Создать обращение", "custom_id": "support_panel_new"},
            {"type": 2, "style": 2, "label": "Мои обращения", "custom_id": "support_panel_list"},
        ],
    }]
    panel_msg = upsert_card(support_ch, TITLE_PANEL, {"embeds": [panel_embed], "components": panel_components})
    pin_message(support_ch, panel_msg)

    # 5. Настройки сервера: иконка, системный канал, правила
    guild_payload: dict[str, Any] = {"name": "MiniLauncher Support", "system_channel_id": news_ch}
    if ICON_PATH.is_file():
        guild_payload["icon"] = "data:image/png;base64," + base64.b64encode(ICON_PATH.read_bytes()).decode("ascii")
    try:
        api("PATCH", f"/guilds/{GUILD_ID}", guild_payload)
        log("Настройки сервера и иконка обновлены")
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] не удалось обновить настройки сервера: {exc}")
    for key, value in (("rules_channel_id", rules_ch), ("public_updates_channel_id", news_ch)):
        try:
            api("PATCH", f"/guilds/{GUILD_ID}", {key: value})
        except Exception:  # noqa: BLE001
            pass

    # 6. Сохраняем конфигурацию для бота
    backup = backup_db() if fresh else None
    config = {
        "support_channel_id": int(support_ch),
        "rules_channel_id": int(rules_ch),
        "tickets_category_id": int(existing_tickets_cat["id"]) if existing_tickets_cat else 0,
        "archive_category_id": int(existing_archive_cat["id"]) if existing_archive_cat else 0,
        "log_channel_id": int(log_ch),
        "staff_role_id": int(staff_role_id),
        "panel_message_id": int(panel_msg),
        "rules_message_id": int(rules_msg),
    }
    save_config(config, fresh=fresh, backup=backup)

    # 7. Итог
    fresh_channels = api("GET", f"/guilds/{GUILD_ID}/channels") or []
    categories = sorted([c for c in fresh_channels if int(c["type"]) == 4], key=lambda c: int(c.get("position", 0)))
    log(f"Готово: категорий {len(categories)}, каналов {len(fresh_channels) - len(categories)}")
    for cat in categories:
        children = sorted(
            [c for c in fresh_channels if str(c.get("parent_id")) == str(cat["id"])],
            key=lambda c: int(c.get("position", 0)),
        )
        names = ", ".join(
            f"{c['name']} ({ {2: 'voice', 15: 'forum'}.get(int(c['type']), 'text') }) [{c['id']}]" for c in children
        ) or "—"
        log(f"  {cat['name']} [{cat['id']}]: {names}")
    log(f"Роль: {STAFF_ROLE_NAME} [{staff_role_id}] | Бот: {BOT_USER_ID} | Инвайт: ruXCpJDeB9")


def main() -> int:
    parser = argparse.ArgumentParser(description="Сборка Discord-сервера MiniLauncher Support")
    parser.add_argument("--fresh", action="store_true", help="Удалить все старые каналы/категории и собрать сервер с нуля")
    args = parser.parse_args()
    try:
        build(fresh=args.fresh)
    except Exception as exc:  # noqa: BLE001
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
