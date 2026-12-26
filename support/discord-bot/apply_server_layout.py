#!/usr/bin/env python3
"""Настройка Discord-сервера MiniLauncher Support через REST API бота.

Скрипт идемпотентен: приводит сервер к целевому набору категорий и каналов
(allowlist), создаёт/переименовывает/перемещает нужное, обновляет права
и информационные сообщения (без дублей), а всё лишнее удаляет.

Запуск: python apply_server_layout.py
"""
from __future__ import annotations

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
COLOR = 0xD99A3A
COLOR_OK = 0x3FB950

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

SUPPORT_CATEGORY = "📌 ПОДДЕРЖКА"
MINILAUNCHER_CATEGORY = "🚀 MINILAUNCHER"
COMMUNITY_CATEGORY = "💬 СООБЩЕСТВО"
TICKETS_CATEGORY = "🎫 ОБРАЩЕНИЯ"
ARCHIVE_CATEGORY = "📁 АРХИВ ОБРАЩЕНИЙ"
ADMIN_CATEGORY = "🛠 АДМИНИСТРАЦИЯ"
VOICE_CATEGORY = "🔊 ГОЛОС"

PERMANENT_VOICE_NAME = "🔊 Общий голос"
EXTRA_VOICE_NAMES = ("🎮 Игровая комната", "🎧 Комната 1", "🎧 Комната 2")
GATEWAY_VOICE_NAME = "➕ Создать комнату"
TEMP_VOICE_PREFIX = "🔊 Комната •"


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            values[k.strip()] = v.strip().strip('"').strip("'")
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

    # Роль поддержки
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

    # Права роли бота: без «Перемещения участников» динамические голосовые комнаты не работают.
    try:
        bot_role = api("GET", f"/guilds/{GUILD_ID}/roles/{BOT_ROLE_ID}")
        role_perms = int(bot_role.get("permissions", 0))
        missing: list[str] = []
        if not role_perms & (1 << 24):
            missing.append("Перемещение участников (Move Members)")
        if not role_perms & (1 << 4):
            missing.append("Управление каналами (Manage Channels)")
        if missing:
            print(
                "[warn] роли бота «" + str(bot_role.get("name", BOT_ROLE_ID)) + "» не хватает прав: "
                + ", ".join(missing)
                + ". Выдайте их роли в настройках сервера или пригласите бота заново по ссылке с permissions=285338640."
            )
    except Exception as exc:  # noqa: BLE001
        print("[warn] проверка прав роли бота:", exc)

    def find_channel(channel_type: int, name: str) -> dict[str, Any] | None:
        for ch in by_id.values():
            if int(ch.get("type", -1)) == channel_type and str(ch.get("name", "")).lower() == name.lower():
                return ch
        return None

    def ensure_category(name: str, position: int, perms: list[dict[str, Any]]) -> str:
        existing = find_channel(4, name)
        if existing is None:
            existing = api("POST", f"/guilds/{GUILD_ID}/channels", {
                "name": name, "type": 4, "position": position, "permission_overwrites": perms,
            })
            by_id[str(existing["id"])] = existing
        else:
            existing = api("PATCH", f"/channels/{existing['id']}", {
                "name": name, "position": position, "permission_overwrites": perms,
            })
            by_id[str(existing["id"])] = existing
        return str(existing["id"])

    def ensure_text(name: str, parent_id: str, position: int, perms: list[dict[str, Any]], topic: str = "") -> str:
        existing = find_channel(0, name)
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
        existing = find_channel(2, name)
        payload = {"name": name, "parent_id": parent_id, "position": position, "permission_overwrites": perms}
        if existing is None:
            existing = api("POST", f"/guilds/{GUILD_ID}/channels", {"type": 2, **payload})
        else:
            existing = api("PATCH", f"/channels/{existing['id']}", payload)
        by_id[str(existing["id"])] = existing
        return str(existing["id"])

    # 1. Категории в нужном порядке (allowlist)
    support_cat = ensure_category(SUPPORT_CATEGORY, 0, READ_ONLY_OVERWRITES)
    minilauncher_cat = ensure_category(MINILAUNCHER_CATEGORY, 1, READ_ONLY_OVERWRITES)
    community_cat = ensure_category(COMMUNITY_CATEGORY, 2, CHAT_OVERWRITES)
    tickets_cat = ensure_category(TICKETS_CATEGORY, 3, PRIVATE_OVERWRITES)
    archive_cat = ensure_category(ARCHIVE_CATEGORY, 4, PRIVATE_OVERWRITES)
    admin_cat = ensure_category(ADMIN_CATEGORY, 5, PRIVATE_OVERWRITES)
    voice_cat = ensure_category(VOICE_CATEGORY, 6, VOICE_OVERWRITES)
    desired_categories = [
        support_cat, minilauncher_cat, community_cat, tickets_cat, archive_cat, admin_cat, voice_cat,
    ]

    # 2. Каналы (allowlist)
    support_ch = ensure_text("поддержка", support_cat, 0, READ_ONLY_OVERWRITES, "Панель поддержки MiniLauncher — создайте обращение в приватном канале")
    rules_ch = ensure_text("правила", support_cat, 1, READ_ONLY_OVERWRITES, "Правила и информация о поддержке MiniLauncher")

    news_ch = ensure_text("новости", minilauncher_cat, 0, READ_ONLY_OVERWRITES, "Новости и важные объявления MiniLauncher")
    updates_ch = ensure_text("обновления", minilauncher_cat, 1, READ_ONLY_OVERWRITES, "Обновления лаунчера и бота")
    guide_ch = ensure_text("установка-и-гайд", minilauncher_cat, 2, READ_ONLY_OVERWRITES, "Как скачать, установить и запустить MiniLauncher")
    ideas_ch = ensure_text("идеи-и-предложения", minilauncher_cat, 3, CHAT_OVERWRITES, "Предложения по лаунчеру и серверу")

    general_ch = ensure_text("общий-чат", community_cat, 0, CHAT_OVERWRITES, "Общее общение участников MiniLauncher")

    log_ch = ensure_text("логи-поддержки", admin_cat, 0, PRIVATE_OVERWRITES, "Логи настроек и обращений поддержки")
    admin_chat_ch = ensure_text("админ-чат", admin_cat, 1, PRIVATE_OVERWRITES, "Закрытый чат администрации")

    voice_ids: list[str] = [ensure_voice(PERMANENT_VOICE_NAME, voice_cat, 0, VOICE_OVERWRITES)]
    for pos, voice_name in enumerate(EXTRA_VOICE_NAMES, start=1):
        voice_ids.append(ensure_voice(voice_name, voice_cat, pos, VOICE_OVERWRITES))
    general_voice = voice_ids[0]
    gateway_voice = ensure_voice(GATEWAY_VOICE_NAME, voice_cat, 1 + len(EXTRA_VOICE_NAMES), VOICE_OVERWRITES)
    voice_ids.append(gateway_voice)

    desired_channels = {
        support_ch, rules_ch, news_ch, updates_ch, guide_ch, ideas_ch,
        general_ch, log_ch, admin_chat_ch, *voice_ids,
    }
    protected_categories = {tickets_cat, archive_cat}
    keep_ids = set(desired_categories) | desired_channels

    # 3. Чистка: удаляем всё, что не входит в allowlist.
    #    Каналы обращений/архива и временные голосовые комнаты «🔊 Комната •» сохраняем.
    def is_temporary_voice(ch: dict[str, Any]) -> bool:
        name = str(ch.get("name", ""))
        return int(ch.get("type", -1)) == 2 and (
            name.startswith(TEMP_VOICE_PREFIX.strip()) or name.startswith("🔊 Комната")
        )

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
        if parent == voice_cat and is_temporary_voice(ch):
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
        [support_ch, rules_ch],
        [news_ch, updates_ch, guide_ch, ideas_ch],
        [general_ch],
        [log_ch, admin_chat_ch],
        voice_ids,
    ):
        for pos, cid in enumerate(group):
            positions.append({"id": cid, "position": pos})
    try:
        api("PATCH", f"/guilds/{GUILD_ID}/channels", positions)
    except Exception as exc:  # noqa: BLE001
        print("[warn] порядок каналов:", exc)

    # 5. Сообщения: обновляем существующие по заголовку embed, не создаём дубли.
    #    Закрепление (pin) не используется: у бота нет права Pin Messages.
    def upsert_message(channel_id: str, title: str, payload: dict[str, Any]) -> str:
        try:
            history = api("GET", f"/channels/{channel_id}/messages?limit=100")
        except Exception:  # noqa: BLE001
            history = []
        existing_id = None
        for msg in history or []:
            author = msg.get("author") or {}
            if str(author.get("id", "")) != BOT_USER_ID:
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

    panel_embed = embed(
        "💬 Поддержка MiniLauncher",
        "Нажмите **«✉️ Создать обращение»** — бот откроет отдельный приватный канал, где вы сможете спокойно переписываться с поддержкой.\n\nПароль Microsoft и коды входа не отправляйте.",
        fields=[
            ("🛠 Что здесь есть", "• Приватный канал под ваш вопрос\n• Переписка с поддержкой как в обычном чате\n• FAQ по лаунчеру и модам\n• Архив обращений и статусы", False),
            ("❓ Частые вопросы", "Готовые ответы по установке, модам, скинам, серверам и аккаунту — кнопка ниже.", False),
            ("📋 Мои обращения", "Список ваших обращений и быстрый переход в канал.", False),
        ],
        footer="Обращения видны только вам и команде поддержки",
    )
    panel_components = [{
        "type": 1,
        "components": [
            {"type": 2, "style": 2, "label": "❓ Частые вопросы", "custom_id": "support_panel_faq"},
            {"type": 2, "style": 1, "label": "✉️ Создать обращение", "custom_id": "support_panel_new"},
            {"type": 2, "style": 2, "label": "📋 Мои обращения", "custom_id": "support_panel_list"},
        ],
    }]
    upsert_message(support_ch, panel_embed["title"], {"embeds": [panel_embed], "components": panel_components})

    rules_embed = embed(
        "📌 Правила MiniLauncher Support",
        "Добро пожаловать! Это пространство MiniLauncher: поддержка, новости, гайды и общение.",
        fields=[
            ("🆘 Как получить помощь", f"Откройте <#{support_ch}> и нажмите **«✉️ Создать обращение»**. Бот создаст приватный канал — опишите проблему и общайтесь там с поддержкой.", False),
            ("📝 Что приложить", "Версию лаунчера, версию Windows, что делали и что произошло. При необходимости — последние строки лога из `%APPDATA%\\MiniLauncher\\logs`.", False),
            ("🤝 Общение", "Уважайте друг друга. Без спама, рекламы, оскорблений, травли и обсуждения запрещённых вещей. Не создавайте обращения ради шутки.", False),
            ("🔐 Безопасность", "Никогда не отправляйте пароль Microsoft, коды входа и платёжные данные. Поддержка их не запрашивает.", False),
            ("👮 Администрация", "Поддержка и администрация могут закрыть обращение и перенести его в архив. Спорные ситуации решает владелец сервера.", False),
        ],
        footer="Спасибо, что вы с нами!",
    )
    upsert_message(rules_ch, rules_embed["title"], {"embeds": [rules_embed]})

    info_cards: list[tuple[str, dict[str, Any]]] = [
        (news_ch, embed(
            "🚀 MiniLauncher Support",
            "Официальный Discord-сервер **Мини-Лаунчера**: здесь можно получить помощь, следить за обновлениями, читать гайды и общаться с другими игроками.",
            fields=[
                ("🆘 Поддержка", f"Первым делом загляните в <#{support_ch}>: там панель создания обращения и частые вопросы.", False),
                ("🚀 Лаунчер", f"Новости — <#{news_ch}>, обновления — <#{updates_ch}>, гайд по установке — <#{guide_ch}>.", False),
                ("💬 Общение", f"Общий чат — <#{general_ch}>, идеи — <#{ideas_ch}>, голосовые комнаты — категория «{VOICE_CATEGORY}».", False),
            ],
            footer="MiniLauncher • поддержка и сообщество",
        )),
        (updates_ch, embed(
            "Мини-Лаунчер 3.7.0 — поддержка в Telegram и Discord",
            "В версии 3.7.0 окно поддержки стало удобнее: теперь в нём два канала — Telegram и Discord.",
            fields=[
                ("Что нового", "• В окне «Поддержка» появилась кнопка Discord-сервера\n• На сервере работают приватные каналы обращений\n• Бот обновления: FAQ по разделам, интерактивный список обращений и кнопки для администратора", False),
                ("Как начать", f"Откройте <#{support_ch}> и нажмите «✉️ Создать обращение» или выберите Telegram-бота в лаунчере.", False),
            ],
            color=COLOR_OK,
            footer="26 декабря 2026 • MiniLauncher",
        )),
        (guide_ch, embed(
            "🛠 Установка и первый запуск MiniLauncher",
            "Короткий гайд для новых игроков.",
            fields=[
                ("1. Скачайте лаунчер", "EXE с официального сайта или канала. Установка не требуется.", False),
                ("2. Запустите", "Нужны Windows 10/11 и WebView2 (обычно уже установлен). Запустите EXE.", False),
                ("3. Создайте инстанс", "Откройте вкладку «Инстансы» → «Новый инстанс», выберите версию Minecraft, загрузчик и память → «Создать инстанс».", False),
                ("4. Играйте", "На главной нажмите «Играть». Моды, ресурспаки и шейдеры ставятся из вкладки «Каталог».", False),
                ("🆘 Если что-то не работает", f"Создайте обращение в <#{support_ch}> и приложите последние строки лога из `%APPDATA%\\MiniLauncher\\logs`.", False),
            ],
            footer="MiniLauncher • установка и запуск",
        )),
        (general_ch, embed(
            "👋 Добро пожаловать в общий чат!",
            "Здесь можно просто общаться и делиться идеями. Для голосового общения загляните в категорию «" + VOICE_CATEGORY + "».",
            fields=[
                ("Полезные каналы", f"🆘 <#{support_ch}> · 🚀 <#{news_ch}> · 💡 <#{ideas_ch}>", False),
                ("Правила", f"Коротко — в <#{rules_ch}>. Без спама, рекламы и токсичности.", False),
            ],
            footer="Приятного общения!",
        )),
        (ideas_ch, embed(
            "💡 Идеи и предложения",
            "Есть идея для лаунчера или сервера? Напишите её здесь: что улучшить, как это должно работать и зачем.",
            footer="Спасибо за идеи!",
        )),
    ]
    for channel_id, card in info_cards:
        try:
            upsert_message(channel_id, card["title"], {"embeds": [card]})
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] сообщение в канале {channel_id}: {exc}")

    # Итоговая сводка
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
    print(
        f"Голос: постоянные комнаты {len(EXTRA_VOICE_NAMES) + 1} шт. (общий [{general_voice}] + запасные), "
        f"шлюз «{GATEWAY_VOICE_NAME}» [{gateway_voice}] | инвайт: ruXCpJDeB9"
    )


if __name__ == "__main__":
    main()
