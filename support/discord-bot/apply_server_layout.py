#!/usr/bin/env python3
"""Оформление Discord-сервера MiniLauncher: компактный хаб вокруг лаунчера.

Скрипт идемпотентно приводит сервер к новой структуре:
- 3 видимые категории: «О лаунчере», «Общение», «Поддержка»;
- один голосовой канал и шлюз для временных комнат;
- скрытые категории обращений, архива и администрации;
- обновляет карточки каналов без создания дублей.

Запуск: python apply_server_layout.py
"""
from __future__ import annotations

import base64
import time
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
GUILD_ID = 1586168386671607952
ADMIN_USER_ID = "758016762355646726"
BOT_USER_ID = "1586166343143784623"
BOT_ROLE_ID = "1586168535254700144"
STAFF_ROLE_ID = "1586171425574883533"

COLOR = 0x9BE564
COLOR_OK = 0x57C785

P_VIEW = 1024
P_SEND = 2048
P_MANAGE_MSG = 8192
P_EMBED = 16384
P_ATTACH = 32768
P_HISTORY = 65536
P_REACTIONS = 64
P_CONNECT = 1048576
P_SPEAK = 2097152
P_STREAM = 512

READ_ONLY_ALLOW = P_VIEW | P_HISTORY | P_REACTIONS
CHAT_ALLOW = P_VIEW | P_SEND | P_HISTORY | P_REACTIONS | P_ATTACH | P_EMBED
VOICE_ALLOW = P_VIEW | P_CONNECT | P_SPEAK | P_STREAM
PRIVATE_DENY = P_VIEW | P_SEND | P_HISTORY
STAFF_ALLOW = P_VIEW | P_SEND | P_MANAGE_MSG | P_EMBED | P_ATTACH | P_HISTORY | P_REACTIONS
STAFF_VOICE_ALLOW = P_VIEW | P_CONNECT | P_SPEAK | P_STREAM

INFO_CATEGORY = "🚀 О ЛАУНЧЕРЕ"
COMMUNITY_CATEGORY = "💬 ОБЩЕНИЕ"
SUPPORT_CATEGORY = "🎫 ПОДДЕРЖКА"
TICKETS_CATEGORY = "🎫 ОБРАЩЕНИЯ"
ARCHIVE_CATEGORY = "📁 АРХИВ"
ADMIN_CATEGORY = "🛠 АДМИНИСТРАЦИЯ"

VOICE_GENERAL_NAME = "🔊 Голос"
VOICE_GATEWAY_NAME = "➕ Создать комнату"
TEMP_VOICE_PREFIX = "🔊 Комната"

CATEGORY_ALIASES = {
    INFO_CATEGORY: ("🚀 MINILAUNCHER",),
    COMMUNITY_CATEGORY: ("💬 СООБЩЕСТВО",),
    SUPPORT_CATEGORY: ("📌 ПОДДЕРЖКА",),
    ARCHIVE_CATEGORY: ("📁 АРХИВ ОБРАЩЕНИЙ",),
}

CHANNEL_ALIASES = {
    "установка": ("установка-и-гайд",),
    "идеи": ("идеи-и-предложения",),
    VOICE_GENERAL_NAME: ("🔊 Общий голос",),
    "панель": ("поддержка",),
    "логи": ("логи-поддержки",),
}


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


TOKEN = load_env()["DISCORD_BOT_TOKEN"]
SESSION = requests.Session()
SESSION.headers.update({"Authorization": f"Bot {TOKEN}", "Content-Type": "application/json"})


def api(method: str, path: str, payload: Any = None, *, ok: tuple[int, ...] = (200, 201, 204)) -> Any:
    url = f"https://discord.com/api/v10{path}"
    response = SESSION.request(method, url, json=payload, timeout=25)
    if response.status_code == 429:
        try:
            wait = float(response.json().get("retry_after", 1.5))
        except Exception:  # noqa: BLE001
            wait = 1.5
        time.sleep(min(max(wait, 0.5), 10.0))
        response = SESSION.request(method, url, json=payload, timeout=25)
    if response.status_code not in ok:
        raise RuntimeError(f"{method} {path}: HTTP {response.status_code} {response.text[:300]}")
    if response.status_code == 204 or not response.text:
        return None
    return response.json()


def overwrites(*, everyone_allow: int = 0, everyone_deny: int = 0, staff_allow: int = STAFF_ALLOW, staff_deny: int = 0) -> list[dict[str, Any]]:
    return [
        {"id": str(GUILD_ID), "type": 0, "allow": str(everyone_allow), "deny": str(everyone_deny)},
        {"id": ADMIN_USER_ID, "type": 1, "allow": str(staff_allow), "deny": str(staff_deny)},
        {"id": BOT_USER_ID, "type": 1, "allow": str(staff_allow), "deny": str(staff_deny)},
        {"id": STAFF_ROLE_ID, "type": 0, "allow": str(staff_allow), "deny": str(staff_deny)},
    ]


READ_ONLY_OVERWRITES = overwrites(everyone_allow=READ_ONLY_ALLOW, everyone_deny=P_SEND)
CHAT_OVERWRITES = overwrites(everyone_allow=CHAT_ALLOW)
VOICE_OVERWRITES = overwrites(everyone_allow=VOICE_ALLOW, staff_allow=STAFF_VOICE_ALLOW)
PRIVATE_OVERWRITES = overwrites(everyone_deny=PRIVATE_DENY)


def embed(title: str, description: str, *, fields: list[tuple[str, str, bool]] | None = None, color: int = COLOR, footer: str = "") -> dict[str, Any]:
    value: dict[str, Any] = {"title": title, "description": description, "color": color}
    if fields:
        value["fields"] = [{"name": name, "value": text, "inline": inline} for name, text, inline in fields]
    if footer:
        value["footer"] = {"text": footer}
    return value


def main() -> None:
    channels = api("GET", f"/guilds/{GUILD_ID}/channels")
    by_id: dict[str, dict[str, Any]] = {str(c["id"]): c for c in channels}

    # Роль поддержки и цвет в стиле лаунчера
    try:
        api("PATCH", f"/guilds/{GUILD_ID}/roles/{STAFF_ROLE_ID}", {
            "name": "🛠 Поддержка",
            "color": COLOR,
            "hoist": True,
            "mentionable": False,
            "permissions": str(STAFF_ALLOW | P_CONNECT | P_SPEAK | P_STREAM),
        })
    except Exception as exc:  # noqa: BLE001
        print("[warn] роль:", exc)

    try:
        bot_role = api("GET", f"/guilds/{GUILD_ID}/roles/{BOT_ROLE_ID}")
        role_perms = int(bot_role.get("permissions", 0))
        missing: list[str] = []
        if not role_perms & (1 << 24):
            missing.append("Перемещение участников (Move Members)")
        if not role_perms & (1 << 4):
            missing.append("Управление каналами (Manage Channels)")
        if missing:
            print("[warn] роли бота не хватает прав: " + ", ".join(missing))
    except Exception as exc:  # noqa: BLE001
        print("[warn] проверка прав роли бота:", exc)

    def names_for(name: str, aliases: tuple[str, ...]) -> set[str]:
        return {item.lower() for item in (name, *aliases)}

    def find_channel(channel_type: int, names: set[str]) -> dict[str, Any] | None:
        for ch in by_id.values():
            if int(ch.get("type", -1)) == channel_type and str(ch.get("name", "")).lower() in names:
                return ch
        return None

    def ensure_category(name: str, position: int, perms: list[dict[str, Any]]) -> str:
        existing = find_channel(4, names_for(name, CATEGORY_ALIASES.get(name, ())))
        payload = {"name": name, "position": position, "permission_overwrites": perms}
        if existing is None:
            existing = api("POST", f"/guilds/{GUILD_ID}/channels", {"type": 4, **payload})
        else:
            existing = api("PATCH", f"/channels/{existing['id']}", payload)
        by_id[str(existing["id"])] = existing
        return str(existing["id"])

    def ensure_text(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str = "") -> str:
        existing = find_channel(0, names_for(name, CHANNEL_ALIASES.get(name, ())))
        payload = {
            "name": name, "parent_id": parent_id, "position": position,
            "permission_overwrites": perms, "topic": topic[:1024],
        }
        if existing is None:
            existing = api("POST", f"/guilds/{GUILD_ID}/channels", {"type": 0, **payload})
        else:
            existing = api("PATCH", f"/channels/{existing['id']}", payload)
        by_id[str(existing["id"])] = existing
        return str(existing["id"])

    def ensure_voice(name: str, parent_id: str, position: int, perms: list[dict[str, Any]]) -> str:
        existing = find_channel(2, names_for(name, CHANNEL_ALIASES.get(name, ())))
        payload = {"name": name, "parent_id": parent_id, "position": position, "permission_overwrites": perms}
        if existing is None:
            existing = api("POST", f"/guilds/{GUILD_ID}/channels", {"type": 2, **payload})
        else:
            existing = api("PATCH", f"/channels/{existing['id']}", payload)
        by_id[str(existing["id"])] = existing
        return str(existing["id"])

    # 1. Категории: 3 видимые + 3 скрытые для обращений и администрации.
    info_cat = ensure_category(INFO_CATEGORY, 0, READ_ONLY_OVERWRITES)
    community_cat = ensure_category(COMMUNITY_CATEGORY, 1, CHAT_OVERWRITES)
    support_cat = ensure_category(SUPPORT_CATEGORY, 2, READ_ONLY_OVERWRITES)
    tickets_cat = ensure_category(TICKETS_CATEGORY, 3, PRIVATE_OVERWRITES)
    archive_cat = ensure_category(ARCHIVE_CATEGORY, 4, PRIVATE_OVERWRITES)
    admin_cat = ensure_category(ADMIN_CATEGORY, 5, PRIVATE_OVERWRITES)
    desired_categories = [info_cat, community_cat, support_cat, tickets_cat, archive_cat, admin_cat]

    # 2. Каналы: 6 текстовых + 2 голосовых видимых, 1 скрытый лог.
    news_ch = ensure_text("новости", info_cat, 0, READ_ONLY_OVERWRITES, "Новости и обновления Мини-Лаунчера")
    guide_ch = ensure_text("установка", info_cat, 1, READ_ONLY_OVERWRITES, "Как скачать, установить и запустить Мини-Лаунчер")
    rules_ch = ensure_text("правила", info_cat, 2, READ_ONLY_OVERWRITES, "Правила и информация о сервере")

    general_ch = ensure_text("общий-чат", community_cat, 0, CHAT_OVERWRITES, "Общение участников MiniLauncher")
    ideas_ch = ensure_text("идеи", community_cat, 1, CHAT_OVERWRITES, "Идеи и предложения по лаунчеру и серверу")
    general_voice = ensure_voice(VOICE_GENERAL_NAME, community_cat, 2, VOICE_OVERWRITES)
    gateway_voice = ensure_voice(VOICE_GATEWAY_NAME, community_cat, 3, VOICE_OVERWRITES)

    support_ch = ensure_text("панель", support_cat, 0, READ_ONLY_OVERWRITES, "Панель поддержки Мини-Лаунчера — создайте обращение в приватном канале")
    log_ch = ensure_text("логи", admin_cat, 0, PRIVATE_OVERWRITES, "Логи обращений и действий поддержки")

    desired_channels = {
        news_ch, guide_ch, rules_ch, general_ch, ideas_ch,
        general_voice, gateway_voice, support_ch, log_ch,
    }
    protected_categories = {tickets_cat, archive_cat}
    keep_ids = set(desired_categories) | desired_channels

    # 3. Удаляем лишние каналы и категории. Тикеты/архив и временные комнаты не трогаем.
    def is_temporary_voice(ch: dict[str, Any]) -> bool:
        return int(ch.get("type", -1)) == 2 and str(ch.get("name", "")).startswith(TEMP_VOICE_PREFIX)

    deleted: list[str] = []
    extra_channels: list[dict[str, Any]] = []
    extra_categories: list[dict[str, Any]] = []
    for ch in list(by_id.values()):
        cid = str(ch["id"])
        if cid in keep_ids:
            continue
        ctype = int(ch.get("type", -1))
        if ctype == 4:
            extra_categories.append(ch)
            continue
        parent = str(ch.get("parent_id") or "")
        if parent in protected_categories:
            continue
        if parent == community_cat and is_temporary_voice(ch):
            continue
        extra_channels.append(ch)

    for ch in sorted(extra_channels, key=lambda c: int(c.get("position", 0))):
        cid = str(ch["id"])
        try:
            api("DELETE", f"/channels/{cid}")
            deleted.append(f"#{ch.get('name', cid)}")
            by_id.pop(cid, None)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] не удалось удалить канал {ch.get('name', cid)} ({cid}): {exc}")

    for ch in sorted(extra_categories, key=lambda c: int(c.get("position", 0))):
        cid = str(ch["id"])
        try:
            api("DELETE", f"/channels/{cid}")
            deleted.append(f"категория {ch.get('name', cid)}")
            by_id.pop(cid, None)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] не удалось удалить категорию {ch.get('name', cid)} ({cid}): {exc}")

    # 4. Порядок категорий и каналов
    positions: list[dict[str, Any]] = []
    for pos, cid in enumerate(desired_categories):
        positions.append({"id": cid, "position": pos})
    for group in (
        [news_ch, guide_ch, rules_ch],
        [general_ch, ideas_ch, general_voice, gateway_voice],
        [support_ch],
        [log_ch],
    ):
        for pos, cid in enumerate(group):
            positions.append({"id": cid, "position": pos})
    try:
        api("PATCH", f"/guilds/{GUILD_ID}/channels", positions)
    except Exception as exc:  # noqa: BLE001
        print("[warn] порядок каналов:", exc)

    # 5. Карточки: обновляем существующие сообщения бота (в том числе со старыми заголовками), не плодим дубли.
    def upsert_card(
        channel_id: str,
        title: str,
        payload: dict[str, Any],
        legacy_titles: tuple[str, ...] = (),
    ) -> str:
        try:
            history = api("GET", f"/channels/{channel_id}/messages?limit=100") or []
        except Exception:  # noqa: BLE001
            history = []
        allowed_titles = {title, *legacy_titles}
        existing_id = None
        for msg in history:
            if str((msg.get("author") or {}).get("id", "")) != BOT_USER_ID:
                continue
            for emb in msg.get("embeds") or []:
                if str(emb.get("title", "")) in allowed_titles:
                    existing_id = str(msg["id"])
                    break
            if existing_id:
                break
        if existing_id:
            api("PATCH", f"/channels/{channel_id}/messages/{existing_id}", payload)
            return existing_id
        sent = api("POST", f"/channels/{channel_id}/messages", payload)
        return str(sent["id"])

    panel_embed = embed(
        "💬 Поддержка MiniLauncher",
        "Нужна помощь с лаунчером? Выберите действие ниже — помогу с установкой, модами, серверами и другими вопросами.\n\nПароль Microsoft и коды входа не отправляйте.",
        fields=[
            ("Частые вопросы", "Готовые ответы по установке, модам, скинам и серверам.", True),
            ("Создать обращение", "Приватный канал только для вас и поддержки.", True),
            ("Мои обращения", "Статусы и переписка по вашим обращениям.", True),
        ],
        footer="MiniLauncher • поддержка",
    )
    panel_components = [{
        "type": 1,
        "components": [
            {"type": 2, "style": 2, "label": "Частые вопросы", "custom_id": "support_panel_faq"},
            {"type": 2, "style": 1, "label": "Создать обращение", "custom_id": "support_panel_new"},
            {"type": 2, "style": 2, "label": "Мои обращения", "custom_id": "support_panel_list"},
        ],
    }]
    cards_to_pin: list[tuple[str, str]] = []
    panel_id = upsert_card(support_ch, panel_embed["title"], {"embeds": [panel_embed], "components": panel_components})
    cards_to_pin.append((support_ch, panel_id))

    rules_embed = embed(
        "📌 Правила MiniLauncher",
        "Добро пожаловать! Это сообщество и поддержка Мини-Лаунчера.",
        fields=[
            ("Как получить помощь", f"Откройте <#{support_ch}> и нажмите **«Создать обращение»** — бот создаст приватный канал для вашего вопроса.", False),
            ("Что приложить", "Версию лаунчера, версию Windows, что делали и что произошло. При необходимости — последние строки лога из `%APPDATA%\\MiniLauncher\\logs`.", False),
            ("Общение", "Уважайте друг друга. Без спама, рекламы, оскорблений и обсуждения запрещённых вещей.", False),
            ("Безопасность", "Никогда не отправляйте пароль Microsoft, коды входа и платёжные данные — поддержка их не запрашивает.", False),
        ],
        footer="MiniLauncher • правила",
    )
    rules_id = upsert_card(rules_ch, rules_embed["title"], {"embeds": [rules_embed]}, legacy_titles=("📌 Правила MiniLauncher Support",))
    cards_to_pin.append((rules_ch, rules_id))

    info_cards: list[tuple[str, dict[str, Any], tuple[str, ...]]] = [
        (news_ch, embed(
            "🚀 MiniLauncher",
            "Официальный сервер **Мини-Лаунчера**: новости, гайд по установке, общение и поддержка в одном месте.",
            fields=[
                ("Поддержка", f"Панель помощи — в <#{support_ch}>. Частые вопросы и обращения доступны в один клик.", False),
                ("Лаунчер", f"Актуальные новости — здесь, гайд по установке — в <#{guide_ch}>. Текущая версия: **3.13.10**.", False),
                ("Общение", f"Чат — <#{general_ch}>, идеи — <#{ideas_ch}>, голос — <#{general_voice}>.", False),
            ],
            footer="MiniLauncher • сообщество и поддержка",
        ), ("🚀 MiniLauncher Support",)),
        (guide_ch, embed(
            "🛠 Установка и первый запуск MiniLauncher",
            "Короткий гайд для новых игроков.",
            fields=[
                ("1. Скачайте лаунчер", "Установщик с официального сайта или из бота поддержки. Установка не требуется: запустите EXE.", False),
                ("2. Запустите", "Нужны Windows 10/11 и WebView2 (обычно уже установлен).", False),
                ("3. Создайте инстанс", "Откройте вкладку «Инстансы» → «Новый инстанс», выберите версию Minecraft, загрузчик и память → «Создать инстанс».", False),
                ("4. Играйте", "На главной нажмите «Играть». Моды, ресурспаки и шейдеры ставятся из вкладки «Каталог».", False),
                ("Если что-то не работает", f"Создайте обращение в <#{support_ch}> и приложите последние строки лога из `%APPDATA%\\MiniLauncher\\logs`.", False),
            ],
            footer="MiniLauncher • установка и запуск",
        ), ()),
        (general_ch, embed(
            "👋 Добро пожаловать в общий чат!",
            "Здесь можно общаться и делиться идеями. Для голоса загляните в канал «" + VOICE_GENERAL_NAME + "».",
            fields=[
                ("Полезные каналы", f"Поддержка — <#{support_ch}> · Новости — <#{news_ch}> · Идеи — <#{ideas_ch}>", False),
                ("Правила", f"Коротко — в <#{rules_ch}>. Без спама, рекламы и токсичности.", False),
            ],
            footer="MiniLauncher • приятного общения",
        ), ()),
        (ideas_ch, embed(
            "💡 Идеи и предложения",
            "Есть идея для лаунчера или сервера? Напишите её здесь: что улучшить, как это должно работать и зачем.",
            footer="MiniLauncher • спасибо за идеи",
        ), ()),
    ]
    for channel_id, card, legacy in info_cards:
        try:
            card_id = upsert_card(channel_id, card["title"], {"embeds": [card]}, legacy_titles=legacy)
            if channel_id in {news_ch, guide_ch}:
                cards_to_pin.append((channel_id, card_id))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] сообщение в канале {channel_id}: {exc}")

    # Закрепляем ключевые карточки, если у бота есть право Pin Messages.
    for channel_id, message_id in cards_to_pin:
        try:
            api("PUT", f"/channels/{channel_id}/pins/{message_id}", None, ok=(200, 201, 204))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] не удалось закрепить сообщение {message_id} в канале {channel_id}: {exc}")

    # Иконка сервера устанавливается, если у бота есть Manage Server.
    icon_path = BASE_DIR / "server-icon.png"
    if icon_path.is_file():
        encoded_icon = base64.b64encode(icon_path.read_bytes()).decode("ascii")
        try:
            api("PATCH", f"/guilds/{GUILD_ID}", {"icon": f"data:image/png;base64,{encoded_icon}"})
            print("Иконка сервера: OK")
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] не удалось установить иконку сервера (нужно право Manage Server): {exc}")

    fresh = api("GET", f"/guilds/{GUILD_ID}/channels")
    cats = sorted([c for c in fresh if int(c["type"]) == 4], key=lambda c: int(c.get("position", 0)))
    print("Удалено:", ", ".join(deleted) if deleted else "ничего")
    print(f"Итог: категорий {len(cats)}, каналов {len(fresh) - len(cats)}")
    for cat in cats:
        kids = sorted(
            [c for c in fresh if str(c.get("parent_id")) == str(cat["id"])],
            key=lambda c: int(c.get("position", 0)),
        )
        names = ", ".join(
            f"{c['name']} ({'voice' if int(c['type']) == 2 else 'text'}) [{c['id']}]" for c in kids
        ) or "—"
        print(f"  {cat['name']} [{cat['id']}]: {names}")
    print(f"Голос: «{VOICE_GENERAL_NAME}» [{general_voice}] + шлюз «{VOICE_GATEWAY_NAME}» [{gateway_voice}] | инвайт: ruXCpJDeB9")


if __name__ == "__main__":
    main()
