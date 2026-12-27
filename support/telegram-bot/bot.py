#!/usr/bin/env python3
"""Telegram-бот поддержки Мини-Лаунчера.

Чистый интерфейс: навигация редактирует одно сообщение, служебные сообщения
пользователя удаляются, у обращений есть тема и статус, а администратор может
ответить или закрыть обращение кнопкой под карточкой.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv_file(path: Path) -> None:
    """Прочитать KEY=VALUE из .env рядом с bot.py, не перекрывая окружение."""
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
FAQ_PATH = BASE_DIR / "faq.json"
DB_PATH = BASE_DIR / "tickets.db"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = os.environ.get("SUPPORT_ADMIN_CHAT_ID", "").strip()
API_BASE = f"https://api.telegram.org/bot{TOKEN}" if TOKEN else ""
POLL_TIMEOUT = 30
MAX_TEXT = 3000
DIVIDER = "───────────────"
MAX_INSTALLER_BYTES = 50 * 1024 * 1024
SITE_URL = "https://oli4ka-dcp.github.io/mini-launcher/"
INSTALLER_URL = "https://oli4ka-dcp.github.io/mini-launcher/downloads/MiniLauncher-Setup.exe"
INSTALLER_RELEASES_URL = "https://github.com/oli4ka-dcp/mini-launcher/releases/latest"

CATEGORIES: list[tuple[str, str]] = [
    ("launch", "🚀 Запуск и установка"),
    ("mods", "🧩 Моды и ресурспаки"),
    ("servers", "🌐 Серверы и сеть"),
    ("skins", "🎨 Скины и темы"),
    ("other", "📌 Другое"),
]
CATEGORY_LABELS = {key: label for key, label in CATEGORIES}

FAQ_CATEGORIES: list[tuple[str, str, str]] = [
    ("setup", "🚀 Установка и запуск", "Первый запуск, Java и обновления"),
    ("mods", "🧩 Моды и каталог", "Моды, ресурспаки и шейдеры"),
    ("custom", "🎨 Скины и темы", "Ely.by и оформление лаунчера"),
    ("server", "🌐 Серверы", "Локальный сервер, Radmin VPN и друзья"),
    ("account", "🔐 Аккаунт и профиль", "Microsoft и офлайн-профиль"),
    ("other", "📜 Логи и помощь", "Логи и как сообщить о проблеме"),
]
FAQ_CATEGORY_LABELS = {key: (label, desc) for key, label, desc in FAQ_CATEGORIES}


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def html_escape(text: Any) -> str:
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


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
                chat_id TEXT NOT NULL,
                username TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(tickets)")}
        for name, ddl in (
            ("client_id", "TEXT NOT NULL DEFAULT ''"),
            ("contact", "TEXT NOT NULL DEFAULT ''"),
            ("instance", "TEXT NOT NULL DEFAULT ''"),
            ("version", "TEXT NOT NULL DEFAULT ''"),
            ("os", "TEXT NOT NULL DEFAULT ''"),
            ("category", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                conn.execute(f"ALTER TABLE tickets ADD COLUMN {name} {ddl}")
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
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_ticket ON messages(ticket_id, id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ui_state (
                chat_id TEXT PRIMARY KEY,
                message_id INTEGER NOT NULL DEFAULT 0,
                mode TEXT NOT NULL DEFAULT '',
                ticket_id INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS installer_cache (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version TEXT NOT NULL DEFAULT '',
                sha256 TEXT NOT NULL DEFAULT '',
                size INTEGER NOT NULL DEFAULT 0,
                file_id TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.commit()


def load_faq() -> list[dict[str, str]]:
    try:
        data = json.loads(FAQ_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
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


def api_call(method: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    if not TOKEN:
        return {"ok": False, "description": "Токен не задан"}
    try:
        response = requests.post(f"{API_BASE}/{method}", json=payload, timeout=timeout)
        data = response.json()
    except (requests.RequestException, ValueError):
        log(f"Telegram API {method}: ошибка сети")
        return {"ok": False, "description": "network"}
    if not isinstance(data, dict):
        return {"ok": False, "description": "invalid response"}
    if not data.get("ok"):
        log(f"Telegram API {method}: {str(data.get('description') or 'ошибка')[:160]}")
    return data


def send_message(chat_id: Any, text: str, keyboard: list[list[dict[str, str]]] | None = None) -> int:
    payload: dict[str, Any] = {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if keyboard is not None:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    data = api_call("sendMessage", payload)
    if data.get("ok"):
        result = data.get("result") or {}
        return int(result.get("message_id") or 0)
    return 0


def edit_message(chat_id: Any, message_id: int, text: str, keyboard: list[list[dict[str, str]]] | None = None) -> bool:
    if not message_id:
        return False
    data = api_call(
        "editMessageText",
        {
            "chat_id": str(chat_id),
            "message_id": int(message_id),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": keyboard or []},
        },
    )
    if data.get("ok"):
        return True
    description = str(data.get("description") or "").lower()
    if "message is not modified" in description:
        return True
    return False


def clear_keyboard(chat_id: Any, message_id: int) -> None:
    if not message_id:
        return
    api_call(
        "editMessageReplyMarkup",
        {"chat_id": str(chat_id), "message_id": int(message_id), "reply_markup": {"inline_keyboard": []}},
    )


def delete_message(chat_id: Any, message_id: int) -> None:
    if not message_id:
        return
    api_call("deleteMessage", {"chat_id": str(chat_id), "message_id": int(message_id)})


def answer_callback(callback_id: str, text: str = "") -> None:
    payload: dict[str, Any] = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text[:190]
    api_call("answerCallbackQuery", payload)


# ------------------------------------------------------------------ установщик лаунчера
def find_installer() -> Path | None:
    env_path = os.environ.get("INSTALLER_PATH", "").strip()
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path).expanduser())
    project_root = BASE_DIR.parent.parent
    candidates.extend([
        BASE_DIR / "downloads" / "MiniLauncher-Setup.exe",
        project_root / "docs" / "downloads" / "MiniLauncher-Setup.exe",
        project_root / "support" / "landing" / "downloads" / "MiniLauncher-Setup.exe",
    ])
    for path in candidates:
        if path.is_file():
            return path
    return None


def installer_version(path: Path, sha256: str) -> str:
    env_version = os.environ.get("INSTALLER_VERSION", "").strip()
    if env_version:
        return env_version
    match = re.search(r"(\d+\.\d+\.\d+)", path.name)
    if match:
        return match.group(1)
    for manifest_path in (path.parent.parent / "updates" / "latest.json", BASE_DIR.parent.parent / "docs" / "updates" / "latest.json"):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(data.get("installer_sha256") or "").lower() == sha256.lower():
            return str(data.get("version") or "актуальная")
    return "актуальная"


def installer_cache_get() -> dict[str, Any] | None:
    with closing(db()) as conn:
        row = conn.execute("SELECT * FROM installer_cache WHERE id = 1").fetchone()
    if not row:
        return None
    return {
        "version": str(row["version"] or ""),
        "sha256": str(row["sha256"] or ""),
        "size": int(row["size"] or 0),
        "file_id": str(row["file_id"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def installer_cache_save(version: str, sha256: str, size: int, file_id: str) -> None:
    with closing(db()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO installer_cache (id, version, sha256, size, file_id, updated_at) VALUES (1, ?, ?, ?, ?, ?)",
            (version, sha256, int(size), file_id, now_iso()),
        )
        conn.commit()


def installer_caption(version: str, size: int) -> str:
    mb = size / (1024 * 1024)
    return (
        f"<b>⬇️ Мини-Лаунчер {html_escape(version)}</b>\n"
        f"Установщик для Windows 10/11 · {mb:.1f} МБ\n\n"
        "<i>Запустите установщик и следуйте подсказкам мастера. "
        "Windows может показать предупреждение SmartScreen — файл без подписи, "
        "нажмите «Подробнее» → «Выполнить в любом случае».</i>"
    )


def send_installer(chat_id: Any) -> bool:
    path = find_installer()
    if not path:
        send_message(
            chat_id,
            "<b>⬇️ Скачать Мини-Лаунчер</b>\n"
            f"{DIVIDER}\n"
            "Установщик сейчас не прикреплён к боту, но его можно скачать с сайта или из релиза:\n"
            f'<a href="{INSTALLER_URL}">Скачать установщик с сайта</a>\n'
            f'<a href="{INSTALLER_RELEASES_URL}">Открыть релизы на GitHub</a>',
            [[{"text": "🌐 Открыть сайт", "url": SITE_URL}]],
        )
        return False
    size = path.stat().st_size
    if size > MAX_INSTALLER_BYTES:
        log(f"Установщик {path.name} больше лимита Telegram Bot API ({size} байт)")
        send_message(
            chat_id,
            f"<b>⬇️ Скачать Мини-Лаунчер</b>\n{DIVIDER}\n"
            "Установщик больше 50 МБ, поэтому отправить его файлом через Telegram нельзя. "
            f'Скачайте с сайта: <a href="{INSTALLER_URL}">MiniLauncher-Setup.exe</a>',
            [[{"text": "🌐 Открыть сайт", "url": SITE_URL}]],
        )
        return False
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    sha256 = digest.hexdigest()
    version = installer_version(path, sha256)
    caption = installer_caption(version, size)
    keyboard = [[{"text": "🌐 Сайт лаунчера", "url": SITE_URL}]]
    cache = installer_cache_get()
    if cache and cache.get("file_id") and cache.get("sha256") == sha256:
        sent = api_call(
            "sendDocument",
            {
                "chat_id": str(chat_id),
                "document": cache["file_id"],
                "caption": caption,
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard},
            },
            timeout=60,
        )
        if sent.get("ok"):
            return True
    if not TOKEN:
        return False
    try:
        with path.open("rb") as fh:
            response = requests.post(
                f"{API_BASE}/sendDocument",
                data={
                    "chat_id": str(chat_id),
                    "caption": caption,
                    "parse_mode": "HTML",
                    "reply_markup": json.dumps({"inline_keyboard": keyboard}, ensure_ascii=False),
                },
                files={"document": (path.name, fh, "application/vnd.microsoft.portable-executable")},
                timeout=120,
            )
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        log(f"Telegram API sendDocument: ошибка сети ({type(exc).__name__})")
        data = {"ok": False}
    if not isinstance(data, dict) or not data.get("ok"):
        log(f"Telegram API sendDocument: {str((data or {}).get('description') or 'ошибка')[:160]}")
        send_message(
            chat_id,
            "<b>Не удалось отправить установщик</b>\n"
            f"{DIVIDER}\n"
            f'Скачайте его с сайта: <a href="{INSTALLER_URL}">MiniLauncher-Setup.exe</a>',
            [[{"text": "🌐 Открыть сайт", "url": SITE_URL}]],
        )
        return False
    result = data.get("result") or {}
    file_id = str(((result.get("document") or {}).get("file_id")) or "")
    if file_id:
        installer_cache_save(version, sha256, size, file_id)
    return True


# ------------------------------------------------------------------ база
def get_ui(chat_id: Any) -> dict[str, Any]:
    with closing(db()) as conn:
        row = conn.execute("SELECT * FROM ui_state WHERE chat_id = ?", (str(chat_id),)).fetchone()
    if row:
        return {"message_id": int(row["message_id"] or 0), "mode": str(row["mode"] or ""), "ticket_id": int(row["ticket_id"] or 0)}
    return {"message_id": 0, "mode": "", "ticket_id": 0}


def save_ui(chat_id: Any, *, message_id: int | None = None, mode: str | None = None, ticket_id: int | None = None) -> None:
    current = get_ui(chat_id)
    values = {
        "message_id": current["message_id"] if message_id is None else int(message_id),
        "mode": current["mode"] if mode is None else mode,
        "ticket_id": current["ticket_id"] if ticket_id is None else int(ticket_id),
    }
    with closing(db()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ui_state (chat_id, message_id, mode, ticket_id, updated_at) VALUES (?, ?, ?, ?, ?)",
            (str(chat_id), values["message_id"], values["mode"], values["ticket_id"], now_iso()),
        )
        conn.commit()


def create_ticket(chat_id: Any, username: str, text: str, category: str = "") -> int:
    ts = now_iso()
    with closing(db()) as conn:
        cur = conn.execute(
            "INSERT INTO tickets (chat_id, username, status, text, created_at, updated_at, category) VALUES (?, ?, 'open', ?, ?, ?, ?)",
            (str(chat_id), username, text, ts, ts, category),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_ticket(ticket_id: int) -> sqlite3.Row | None:
    with closing(db()) as conn:
        return conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()


def get_tickets_for_chat(chat_id: Any, limit: int = 8) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM tickets WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (str(chat_id), int(limit)),
        ).fetchall()


def add_message(ticket_id: int, sender: str, text: str) -> int:
    with closing(db()) as conn:
        cur = conn.execute(
            "INSERT INTO messages (ticket_id, sender, text, created_at) VALUES (?, ?, ?, ?)",
            (int(ticket_id), sender, text, now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_ticket(ticket_id: int, status: str) -> None:
    with closing(db()) as conn:
        conn.execute(
            "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
            (status, now_iso(), int(ticket_id)),
        )
        conn.commit()


def is_admin(chat_id: Any) -> bool:
    return bool(ADMIN_CHAT_ID) and str(chat_id) == str(ADMIN_CHAT_ID)


def status_label(status: str) -> str:
    return {"open": "ожидает ответа", "answered": "есть ответ", "closed": "закрыто"}.get(status, status)


def parse_category_mode(mode: str) -> str:
    if mode.startswith("awaiting_problem:"):
        return CATEGORY_LABELS.get(mode.split(":", 1)[1], "📌 Другое")
    if mode == "awaiting_problem":
        return "📌 Другое"
    return "📌 Другое"


# ------------------------------------------------------------------ экраны
WELCOME_TEXT = (
    "<b>💬 Поддержка Мини-Лаунчера</b>\n"
    f"<i>Поможем с запуском, модами, серверами и другими вопросами.</i>\n"
    f"{DIVIDER}\n"
    "Выберите раздел — я передам обращение администратору и пришлю ответ сюда.\n"
    "Установщик лаунчера можно скачать кнопкой ниже.\n\n"
    "<blockquote>Пароль Microsoft и коды входа не отправляйте.</blockquote>"
)
HELP_TEXT = (
    "<b>💡 Как пользоваться поддержкой</b>\n"
    f"{DIVIDER}\n"
    "• <b>Скачать лаунчер</b> — бот пришлёт актуальный установщик для Windows.\n"
    "• <b>Частые вопросы</b> — готовые ответы по установке, запуску, модам, скинам и серверам.\n"
    "• <b>Написать в поддержку</b> — выберите тему и опишите проблему одним сообщением.\n"
    "• <b>Мои обращения</b> — статусы ваших обращений.\n"
    "• Скины Ely.by и вход Microsoft пока в бете — возможны ошибки.\n\n"
    "Команды: <code>/start</code> — меню, <code>/download</code> — установщик, <code>/faq</code> — вопросы, <code>/bug</code> — новое обращение, <code>/cancel</code> — отмена."
)


def main_keyboard() -> list[list[dict[str, str]]]:
    return [
        [{"text": "⬇️ Скачать лаунчер", "callback_data": "download:installer"}],
        [{"text": "❓ Частые вопросы", "callback_data": "faq:menu"}],
        [{"text": "✉️ Написать в поддержку", "callback_data": "bug:start"}],
        [{"text": "📋 Мои обращения", "callback_data": "tickets:list"}],
    ]


def categories_keyboard() -> list[list[dict[str, str]]]:
    rows = [[{"text": label, "callback_data": f"cat:{key}"}] for key, label in CATEGORIES]
    rows.append([{"text": "⬅️ Назад", "callback_data": "menu:main"}])
    return rows


def faq_categories_keyboard() -> list[list[dict[str, str]]]:
    rows: list[list[dict[str, str]]] = []
    for key, label, _desc in FAQ_CATEGORIES:
        count = len(faq_in_category(key))
        if count:
            rows.append([{"text": f"{label} · {count}", "callback_data": f"faq:cat:{key}"}])
    rows.append([{"text": "🏠 В меню", "callback_data": "menu:main"}])
    return rows


def faq_category_keyboard(category: str) -> list[list[dict[str, str]]]:
    rows = [
        [{"text": f"{item['emoji']} {item['title']}", "callback_data": f"faq:item:{item['id']}"}]
        for item in faq_in_category(category)
    ]
    rows.append([{"text": "⬅️ К разделам", "callback_data": "faq:menu"}])
    rows.append([{"text": "🏠 В меню", "callback_data": "menu:main"}])
    return rows


def find_faq(item_id: str) -> dict[str, str] | None:
    for item in FAQ:
        if item["id"] == item_id:
            return item
    return None


def admin_ticket_keyboard(ticket_id: int) -> list[list[dict[str, str]]]:
    return [
        [
            {"text": "💬 Ответить", "callback_data": f"adm:reply:{ticket_id}"},
            {"text": "🔒 Закрыть", "callback_data": f"adm:close:{ticket_id}"},
        ],
        [{"text": "📂 Открыть переписку", "callback_data": f"adm:view:{ticket_id}"}],
    ]


def show_screen(
    chat_id: Any,
    text: str,
    keyboard: list[list[dict[str, str]]] | None = None,
    message_id: int | None = None,
) -> int:
    """Обновить текущий экран пользователя; старое сообщение удалить при замене."""
    ui = get_ui(chat_id)
    old_saved = int(ui["message_id"] or 0)
    target = int(message_id or old_saved or 0)
    if target:
        if edit_message(chat_id, target, text, keyboard):
            save_ui(chat_id, message_id=target)
            if old_saved and old_saved != target:
                delete_message(chat_id, old_saved)
            return target
        delete_message(chat_id, target)
    if old_saved and old_saved != target:
        delete_message(chat_id, old_saved)
    new_id = send_message(chat_id, text, keyboard)
    save_ui(chat_id, message_id=new_id)
    return new_id


def show_main(chat_id: Any, message_id: int | None = None) -> None:
    save_ui(chat_id, mode="", ticket_id=0)
    show_screen(chat_id, WELCOME_TEXT, main_keyboard(), message_id)


def show_categories(chat_id: Any, message_id: int | None = None) -> None:
    save_ui(chat_id, mode="", ticket_id=0)
    text = f"<b>✉️ Новое обращение</b>\n{DIVIDER}\n<i>Выберите тему вопроса — так администратор быстрее сориентируется.</i>"
    show_screen(chat_id, text, categories_keyboard(), message_id)


def show_faq_menu(chat_id: Any, message_id: int | None = None) -> None:
    save_ui(chat_id, mode="")
    if not FAQ:
        show_screen(chat_id, f"<b>❓ Частые вопросы</b>\n{DIVIDER}\n<i>База знаний пока пуста. Напишите вопрос — я передам его администратору.</i>", main_keyboard(), message_id)
        return
    sections = [
        f"{label} — <b>{len(faq_in_category(key))}</b>"
        for key, label, _desc in FAQ_CATEGORIES
        if faq_in_category(key)
    ]
    text = (
        "<b>❓ Частые вопросы</b>\n"
        f"{DIVIDER}\n"
        "<i>Собрали ответы на самые частые вопросы о Мини-Лаунчере.\n"
        "Выберите раздел — внутри от одного до трёх коротких вопросов с подсказками.</i>\n\n"
        + "\n".join(sections)
        + "\n\n<i>Если не нашли ответ, нажмите «Написать в поддержку» или отправьте /bug.</i>"
    )
    show_screen(chat_id, text, faq_categories_keyboard(), message_id)


def show_faq_category(chat_id: Any, category: str, message_id: int | None = None) -> None:
    save_ui(chat_id, mode="")
    label, desc = FAQ_CATEGORY_LABELS.get(category, (FAQ_CATEGORY_LABELS["other"][0], FAQ_CATEGORY_LABELS["other"][1]))
    if category not in FAQ_CATEGORY_LABELS:
        category = "other"
    items = faq_in_category(category)
    text = (
        f"<b>{label}</b>\n"
        f"{DIVIDER}\n"
        f"<i>{html_escape(desc)}</i>\n\n"
        "Выберите вопрос:"
    )
    if not items:
        show_screen(chat_id, text + "\n\n<i>В этом разделе пока нет статей.</i>", faq_categories_keyboard(), message_id)
        return
    show_screen(chat_id, text, faq_category_keyboard(category), message_id)


def show_faq_item(chat_id: Any, item: dict[str, str], message_id: int | None = None) -> None:
    save_ui(chat_id, mode="")
    category = str(item.get("category") or "other")
    emoji = str(item.get("emoji") or "❓")
    text = f"<b>{emoji} {html_escape(item['title'])}</b>\n{DIVIDER}\n<blockquote>{html_escape(item['answer'])}</blockquote>"
    keyboard = [
        [{"text": "⬅️ К разделу", "callback_data": f"faq:cat:{category}"}],
        [{"text": "❓ Другие вопросы", "callback_data": "faq:menu"}],
        [{"text": "✉️ Написать в поддержку", "callback_data": "bug:start"}],
        [{"text": "🏠 В меню", "callback_data": "menu:main"}],
    ]
    show_screen(chat_id, text, keyboard, message_id)


TICKET_PAGE_SIZE = 5


def status_icon(status: str) -> str:
    return {"open": "🟡", "answered": "🟢", "closed": "⚫"}.get(status, "⚪")


def category_icon(category: str) -> str:
    text = str(category or "").strip()
    if not text:
        return "📌"
    first = text.split()[0]
    return first if len(first) <= 4 and not first.isalnum() else "📌"


def get_messages(ticket_id: int, limit: int = 300) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM messages WHERE ticket_id = ? ORDER BY id ASC LIMIT ?",
            (int(ticket_id), int(limit)),
        ).fetchall()


def get_ticket_stats() -> dict[str, int]:
    stats = {"open": 0, "answered": 0, "closed": 0}
    with closing(db()) as conn:
        for row in conn.execute("SELECT status, COUNT(*) AS c FROM tickets GROUP BY status"):
            stats[str(row["status"])] = int(row["c"] or 0)
    return stats


def get_recent_tickets(limit: int = 40) -> list[sqlite3.Row]:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM tickets ORDER BY CASE status WHEN 'closed' THEN 1 ELSE 0 END, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()


def show_tickets(chat_id: Any, message_id: int | None = None, page: int = 0) -> None:
    save_ui(chat_id, mode="")
    rows = get_tickets_for_chat(chat_id, limit=30)
    if not rows:
        show_screen(
            chat_id,
            f"<b>📋 Мои обращения</b>\n{DIVIDER}\n<i>У вас пока нет обращений.</i>",
            [[{"text": "✉️ Написать в поддержку", "callback_data": "bug:start"}], [{"text": "🏠 В меню", "callback_data": "menu:main"}]],
            message_id,
        )
        return
    pages = max(1, (len(rows) + TICKET_PAGE_SIZE - 1) // TICKET_PAGE_SIZE)
    page = max(0, min(int(page), pages - 1))
    chunk = rows[page * TICKET_PAGE_SIZE:(page + 1) * TICKET_PAGE_SIZE]
    text = (
        "<b>📋 Мои обращения</b>\n"
        f"{DIVIDER}\n"
        f"<i>Всего обращений: {len(rows)}. Нажмите на обращение, чтобы открыть переписку.</i>"
    )
    keyboard: list[list[dict[str, str]]] = []
    for row in chunk:
        label = f"{status_icon(str(row['status']))} #{row['id']} · {category_icon(str(row['category'] or ''))} · {status_label(str(row['status']))}"
        keyboard.append([{"text": label, "callback_data": f"ticket:view:{row['id']}"}])
    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append({"text": "⬅️ Назад", "callback_data": f"tickets:list:{page - 1}"})
    if page + 1 < pages:
        nav.append({"text": "Далее ➡️", "callback_data": f"tickets:list:{page + 1}"})
    if nav:
        keyboard.append(nav)
    keyboard.append([{"text": "✉️ Новое обращение", "callback_data": "bug:start"}])
    keyboard.append([{"text": "🏠 В меню", "callback_data": "menu:main"}])
    show_screen(chat_id, text, keyboard, message_id)


def show_ticket_thread(
    chat_id: Any,
    ticket_id: int,
    message_id: int | None = None,
    *,
    admin_view: bool = False,
    notice: str = "",
) -> None:
    row = get_ticket(ticket_id)
    if not row:
        show_screen(
            chat_id,
            f"<b>Обращение не найдено</b>\n{DIVIDER}\n<i>Возможно, оно было удалено.</i>",
            [[{"text": "🏠 В меню", "callback_data": "menu:main"}]],
            message_id,
        )
        return
    if not admin_view and str(row["chat_id"]) != str(chat_id):
        show_screen(
            chat_id,
            f"<b>Обращение не найдено</b>\n{DIVIDER}\n<i>Это обращение другого пользователя.</i>",
            [[{"text": "🏠 В меню", "callback_data": "menu:main"}]],
            message_id,
        )
        return
    rows = get_messages(ticket_id)
    items = [{"sender": str(m["sender"] or "user"), "text": str(m["text"] or "")} for m in rows]
    if not items:
        items = [{"sender": "user", "text": str(row["text"] or "")}]
    selected: list[str] = []
    total = 0
    for item in reversed(items):
        sender = item["sender"]
        text = item["text"].strip()
        if not text:
            continue
        if sender == "system":
            block = f"<i>{html_escape(text[:600])}</i>"
        else:
            if len(text) > 450:
                text = text[:447] + "…"
            if sender == "admin":
                label = "💬 <b>Поддержка</b>"
            else:
                label = f"👤 <b>{html_escape(row['username'] or 'Пользователь')}</b>"
            block = f"{label}\n<blockquote>{html_escape(text)}</blockquote>"
        if selected and total + len(block) > 2700:
            break
        selected.append(block)
        total += len(block) + 2
    selected.reverse()
    status = str(row["status"] or "open")
    category = str(row["category"] or "📌 Другое")
    header = (
        f"<b>📋 Обращение #{row['id']}</b>\n"
        f"<b>Статус:</b> {status_icon(status)} {status_label(status)}\n"
        f"<b>Тема:</b> {html_escape(category)}"
    )
    if admin_view:
        header += f"\n<b>👤 Пользователь:</b> {html_escape(row['username'])} · <code>{html_escape(row['chat_id'])}</code>"
    header += f"\n{DIVIDER}"
    if notice:
        header = f"<b>✅ {html_escape(notice)}</b>\n" + header
    if len(selected) < len(items):
        header += f"\n<i>Показаны последние {len(selected)} из {len(items)} сообщений.</i>"
    text = header + ("\n\n" + "\n\n".join(selected) if selected else "")
    keyboard: list[list[dict[str, str]]] = []
    if admin_view:
        if status != "closed":
            keyboard.append([
                {"text": "💬 Ответить", "callback_data": f"adm:reply:{ticket_id}"},
                {"text": "🔒 Закрыть", "callback_data": f"adm:close:{ticket_id}"},
            ])
        keyboard.append([{"text": "📂 Все обращения", "callback_data": "adm:list:0"}])
    else:
        if status != "closed":
            keyboard.append([{"text": "✍️ Дополнить", "callback_data": f"ticket:reply:{ticket_id}"}])
        else:
            keyboard.append([{"text": "✉️ Новое обращение", "callback_data": "bug:start"}])
        keyboard.append([{"text": "⬅️ Мои обращения", "callback_data": "tickets:list:0"}, {"text": "🏠 В меню", "callback_data": "menu:main"}])
    show_screen(chat_id, text, keyboard, message_id)


def show_admin_tickets(chat_id: Any, page: int = 0, message_id: int | None = None) -> None:
    rows = get_recent_tickets(40)
    stats = get_ticket_stats()
    if not rows:
        show_screen(
            chat_id,
            f"<b>📋 Обращения</b>\n{DIVIDER}\n<i>Обращений пока нет.</i>",
            [[{"text": "🔄 Обновить", "callback_data": "adm:list:0"}]],
            message_id,
        )
        return
    pages = max(1, (len(rows) + TICKET_PAGE_SIZE - 1) // TICKET_PAGE_SIZE)
    page = max(0, min(int(page), pages - 1))
    chunk = rows[page * TICKET_PAGE_SIZE:(page + 1) * TICKET_PAGE_SIZE]
    text = (
        "<b>📋 Обращения</b>\n"
        f"{DIVIDER}\n"
        f"🟡 Ожидают ответа: <b>{stats.get('open', 0)}</b>\n"
        f"🟢 Есть ответ: <b>{stats.get('answered', 0)}</b>\n"
        f"⚫ Закрыто: <b>{stats.get('closed', 0)}</b>\n\n"
        "<i>Нажмите на обращение, чтобы открыть переписку и ответить.</i>"
    )
    keyboard: list[list[dict[str, str]]] = []
    for row in chunk:
        username = str(row["username"] or "пользователь")
        if len(username) > 14:
            username = username[:13] + "…"
        label = f"{status_icon(str(row['status']))} #{row['id']} · {category_icon(str(row['category'] or ''))} {username}"
        keyboard.append([{"text": label, "callback_data": f"adm:view:{row['id']}"}])
    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append({"text": "⬅️ Назад", "callback_data": f"adm:list:{page - 1}"})
    if page + 1 < pages:
        nav.append({"text": "Далее ➡️", "callback_data": f"adm:list:{page + 1}"})
    if nav:
        keyboard.append(nav)
    keyboard.append([{"text": "🔄 Обновить", "callback_data": f"adm:list:{page}"}])
    show_screen(chat_id, text, keyboard, message_id)


def start_new_ticket_prompt(chat_id: Any, category_key: str, message_id: int | None = None) -> None:
    label = CATEGORY_LABELS.get(category_key, "📌 Другое")
    save_ui(chat_id, mode=f"awaiting_problem:{category_key}" if category_key else "awaiting_problem", ticket_id=0)
    text = (
        "<b>✉️ Новое обращение</b>\n"
        f"<b>Тема:</b> {label}\n"
        f"{DIVIDER}\n"
        "Опишите вопрос одним сообщением. Чем подробнее, тем быстрее ответим."
    )
    show_screen(chat_id, text, [[{"text": "Отмена", "callback_data": "menu:main"}]], message_id)


def start_reply_prompt(chat_id: Any, ticket_id: int, message_id: int | None = None) -> None:
    row = get_ticket(ticket_id)
    if not row or str(row["chat_id"]) != str(chat_id):
        show_screen(chat_id, f"<b>Обращение не найдено</b>\n{DIVIDER}\n<i>Возможно, оно было удалено.</i>", [[{"text": "🏠 В меню", "callback_data": "menu:main"}]], message_id)
        return
    if str(row["status"]) == "closed":
        show_screen(
            chat_id,
            f"<b>🔒 Обращение #{ticket_id} закрыто</b>\n{DIVIDER}\n<i>Если вопрос остался, создайте новое обращение.</i>",
            [[{"text": "✉️ Новое обращение", "callback_data": "bug:start"}], [{"text": "🏠 В меню", "callback_data": "menu:main"}]],
            message_id,
        )
        return
    save_ui(chat_id, mode="awaiting_reply", ticket_id=ticket_id)
    text = f"<b>✍️ Дополнение к обращению #{ticket_id}</b>\n{DIVIDER}\nНапишите сообщение — я передам его администратору."
    show_screen(chat_id, text, [[{"text": "Отмена", "callback_data": "menu:main"}]], message_id)


# ------------------------------------------------------------------ уведомления администратору
def notify_admin_new_ticket(ticket_id: int, chat_id: Any, username: str, text: str, category: str = "") -> None:
    if not ADMIN_CHAT_ID:
        return
    category_line = f"<b>📂 Тема:</b> {html_escape(category or '📌 Другое')}\n"
    message = (
        f"<b>🆕 Новое обращение #{ticket_id}</b>\n"
        f"{DIVIDER}\n"
        f"<b>👤 Пользователь:</b> {html_escape(username)}\n"
        f"<b>🆔 chat_id:</b> <code>{html_escape(chat_id)}</code>\n"
        f"{category_line}"
        f"<b>🕒 Время:</b> {now_iso()}\n"
        f"{DIVIDER}\n"
        f"<blockquote>{html_escape(text)}</blockquote>\n"
        f"<i>Нажмите «Ответить» ниже или отправьте</i> <code>/answer {ticket_id} текст</code>"
    )
    send_message(ADMIN_CHAT_ID, message, admin_ticket_keyboard(ticket_id))


def notify_admin_user_message(ticket_id: int, username: str, text: str) -> None:
    if not ADMIN_CHAT_ID:
        return
    message = (
        f"<b>💬 Сообщение по обращению #{ticket_id}</b>\n"
        f"{DIVIDER}\n"
        f"<b>👤 От:</b> {html_escape(username)}\n"
        f"<b>🕒 Время:</b> {now_iso()}\n"
        f"{DIVIDER}\n"
        f"<blockquote>{html_escape(text)}</blockquote>"
    )
    send_message(ADMIN_CHAT_ID, message, admin_ticket_keyboard(ticket_id))


def send_answer_to_user(ticket_id: int, row: sqlite3.Row, answer_text: str) -> bool:
    user_chat = str(row["chat_id"] or "")
    if not user_chat.lstrip("-").isdigit():
        return False
    message = (
        f"<b>💬 Ответ поддержки</b>\n"
        f"Обращение <b>#{ticket_id}</b>\n"
        f"{DIVIDER}\n"
        f"<blockquote>{html_escape(answer_text)}</blockquote>"
    )
    send_message(
        user_chat,
        message,
        [
            [{"text": "📂 Открыть обращение", "callback_data": f"ticket:view:{ticket_id}"}],
            [
                {"text": "✍️ Ответить", "callback_data": f"ticket:reply:{ticket_id}"},
                {"text": "🏠 В меню", "callback_data": "menu:main"},
            ],
        ],
    )
    return True


def close_ticket(ticket_id: int, row: sqlite3.Row) -> bool:
    add_message(ticket_id, "system", "Обращение закрыто администратором.")
    update_ticket(ticket_id, "closed")
    user_chat = str(row["chat_id"] or "")
    if not user_chat.lstrip("-").isdigit():
        return False
    send_message(
        user_chat,
        f"<b>🔒 Обращение #{ticket_id} закрыто</b>\n{DIVIDER}\n<i>Если вопрос остался, создайте новое обращение.</i>",
        [[{"text": "✉️ Новое обращение", "callback_data": "bug:start"}], [{"text": "🏠 В меню", "callback_data": "menu:main"}]],
    )
    return True


def start_admin_reply_prompt(admin_chat: Any, ticket_id: int, callback_id: str = "") -> None:
    row = get_ticket(ticket_id)
    if not row:
        if callback_id:
            answer_callback(callback_id, "Обращение не найдено")
        return
    if str(row["status"]) == "closed":
        if callback_id:
            answer_callback(callback_id, "Обращение уже закрыто")
        return
    if callback_id:
        answer_callback(callback_id, "Отправьте ответ одним сообщением")
    prompt = (
        f"<b>💬 Ответ на обращение #{ticket_id}</b>\n"
        f"{DIVIDER}\n"
        "Отправьте ответ одним сообщением — он сразу уйдёт пользователю.\n\n"
        "<i>Для отмены отправьте /cancel.</i>"
    )
    prompt_id = send_message(admin_chat, prompt, [[{"text": "Отмена", "callback_data": f"adm:cancel:{ticket_id}"}]])
    save_ui(admin_chat, message_id=prompt_id, mode=f"admin_reply:{ticket_id}", ticket_id=ticket_id)


# ------------------------------------------------------------------ обработка
def handle_admin_command(chat_id: Any, text: str, message_id: int = 0) -> bool:
    parts = text.strip().split(maxsplit=2)
    cmd = parts[0].split("@", 1)[0].lower() if parts else ""
    if not cmd.startswith("/"):
        return False
    if cmd == "/whoami":
        send_message(chat_id, f"<b>🆔 Ваш chat_id</b>\n{DIVIDER}\n<code>{html_escape(chat_id)}</code>")
        return True
    admin_cmds = {"/tickets", "/answer", "/close"}
    if cmd not in admin_cmds:
        return False
    if not ADMIN_CHAT_ID:
        send_message(chat_id, "Команды администратора отключены: не задан <code>SUPPORT_ADMIN_CHAT_ID</code>.")
        return True
    if not is_admin(chat_id):
        send_message(chat_id, "Недостаточно прав.")
        return True
    if cmd == "/tickets":
        show_admin_tickets(chat_id, 0, get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return True
    if cmd in {"/answer", "/close"}:
        try:
            ticket_id = int(parts[1])
        except (IndexError, ValueError):
            usage = "/answer НОМЕР текст" if cmd == "/answer" else "/close НОМЕР"
            send_message(chat_id, f"Использование: <code>{usage}</code>")
            return True
        row = get_ticket(ticket_id)
        if not row:
            send_message(chat_id, f"Обращение #{ticket_id} не найдено.")
            return True
        if cmd == "/answer":
            answer_text = parts[2].strip() if len(parts) >= 3 else ""
            if not answer_text:
                send_message(chat_id, f"Использование: <code>/answer {ticket_id} текст ответа</code>")
                return True
            add_message(ticket_id, "admin", answer_text)
            update_ticket(ticket_id, "answered")
            if send_answer_to_user(ticket_id, row, answer_text):
                send_message(chat_id, f"<b>✅ Ответ по обращению #{ticket_id} отправлен</b>")
            else:
                send_message(chat_id, f"Ответ сохранён, но обращение #{ticket_id} не привязано к Telegram-чату.")
        else:
            if close_ticket(ticket_id, row):
                send_message(chat_id, f"<b>🔒 Обращение #{ticket_id} закрыто</b>")
            else:
                send_message(chat_id, f"Обращение #{ticket_id} закрыто, но оно не привязано к Telegram-чату.")
        return True
    return False


def handle_admin_pending(chat_id: Any, text: str, message_id: int) -> bool:
    if not is_admin(chat_id):
        return False
    ui = get_ui(chat_id)
    mode = str(ui["mode"] or "")
    if not mode.startswith("admin_reply:"):
        return False
    ticket_id = int(ui["ticket_id"] or 0)
    if not ticket_id:
        try:
            ticket_id = int(mode.split(":", 1)[1])
        except ValueError:
            ticket_id = 0
    prompt_id = int(ui["message_id"] or 0)
    cmd = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
    if cmd == "/cancel":
        delete_message(chat_id, message_id)
        save_ui(chat_id, mode="", ticket_id=0)
        if prompt_id:
            edit_message(chat_id, prompt_id, f"<b>✖️ Ответ на обращение #{ticket_id or '—'} отменён</b>")
        return True
    if text.startswith("/"):
        save_ui(chat_id, mode="", ticket_id=0)
        return False
    row = get_ticket(ticket_id) if ticket_id else None
    if not row:
        save_ui(chat_id, mode="", ticket_id=0)
        delete_message(chat_id, message_id)
        if prompt_id:
            edit_message(chat_id, prompt_id, "<b>Обращение не найдено</b>")
        return True
    if str(row["status"]) == "closed":
        save_ui(chat_id, mode="", ticket_id=0)
        delete_message(chat_id, message_id)
        if prompt_id:
            edit_message(chat_id, prompt_id, f"<b>🔒 Обращение #{ticket_id} уже закрыто</b>")
        return True
    add_message(ticket_id, "admin", text)
    update_ticket(ticket_id, "answered")
    send_answer_to_user(ticket_id, row, text)
    delete_message(chat_id, message_id)
    save_ui(chat_id, mode="", ticket_id=0)
    excerpt = text if len(text) <= 300 else text[:297] + "…"
    if prompt_id:
        edit_message(
            chat_id,
            prompt_id,
            f"<b>✅ Ответ по обращению #{ticket_id} отправлен</b>\n{DIVIDER}\n<blockquote>{html_escape(excerpt)}</blockquote>",
        )
    return True


def handle_plain_text(chat_id: Any, username: str, text: str, user_message_id: int) -> None:
    ui = get_ui(chat_id)
    if len(text) > MAX_TEXT:
        delete_message(chat_id, user_message_id)
        show_screen(
            chat_id,
            f"<b>Сообщение слишком длинное</b>\n{DIVIDER}\n<i>Максимум — {MAX_TEXT} символов. Попробуйте короче.</i>",
            [[{"text": "Отмена", "callback_data": "menu:main"}]],
            ui["message_id"] or None,
        )
        return
    if ui["mode"] == "awaiting_reply" and ui["ticket_id"]:
        ticket_id = int(ui["ticket_id"])
        row = get_ticket(ticket_id)
        if row and str(row["chat_id"]) == str(chat_id) and str(row["status"]) != "closed":
            add_message(ticket_id, "user", text)
            update_ticket(ticket_id, "open")
            save_ui(chat_id, mode="", ticket_id=ticket_id)
            notify_admin_user_message(ticket_id, username, text)
            delete_message(chat_id, user_message_id)
            show_ticket_thread(chat_id, ticket_id, admin_view=False, notice="Сообщение отправлено")
            return
        save_ui(chat_id, mode="", ticket_id=0)
    category = parse_category_mode(str(ui["mode"] or ""))
    ticket_id = create_ticket(chat_id, username, text, category=category)
    add_message(ticket_id, "user", text)
    notify_admin_new_ticket(ticket_id, chat_id, username, text, category=category)
    save_ui(chat_id, mode="", ticket_id=ticket_id)
    delete_message(chat_id, user_message_id)
    card = (
        f"<b>✅ Обращение #{ticket_id} создано</b>\n"
        f"<b>Тема:</b> {category}\n"
        "<b>Статус:</b> <i>ожидает ответа</i>\n"
        f"{DIVIDER}\n"
        f"<blockquote>{html_escape(text)}</blockquote>\n"
        "Ответ придёт в этот чат."
    )
    show_screen(
        chat_id,
        card,
        [
            [{"text": "➕ Дополнить", "callback_data": f"ticket:reply:{ticket_id}"}],
            [{"text": "🏠 В меню", "callback_data": "menu:main"}],
        ],
    )


def handle_callback(query: dict[str, Any]) -> None:
    callback_id = str(query.get("id") or "")
    data = str(query.get("data") or "")
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = int(message.get("message_id") or 0)
    if not chat_id:
        answer_callback(callback_id)
        return
    admin = is_admin(chat_id)
    if data.startswith("adm:"):
        if not admin:
            answer_callback(callback_id, "Нет доступа")
            return
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        try:
            ticket_id = int(parts[2]) if len(parts) > 2 else 0
        except ValueError:
            ticket_id = 0
        if action == "list":
            try:
                page = int(parts[2]) if len(parts) > 2 else 0
            except ValueError:
                page = 0
            answer_callback(callback_id)
            show_admin_tickets(chat_id, page, message_id or None)
        elif action == "view" and ticket_id:
            answer_callback(callback_id)
            show_ticket_thread(chat_id, ticket_id, message_id or None, admin_view=True)
        elif action == "reply" and ticket_id:
            start_admin_reply_prompt(chat_id, ticket_id, callback_id)
        elif action == "close" and ticket_id:
            row = get_ticket(ticket_id)
            if not row:
                answer_callback(callback_id, "Обращение не найдено")
            elif str(row["status"]) == "closed":
                answer_callback(callback_id, "Обращение уже закрыто")
                show_ticket_thread(chat_id, ticket_id, message_id or None, admin_view=True)
            else:
                close_ticket(ticket_id, row)
                answer_callback(callback_id, f"Обращение #{ticket_id} закрыто")
                show_ticket_thread(chat_id, ticket_id, message_id or None, admin_view=True)
        elif action == "cancel":
            save_ui(chat_id, mode="", ticket_id=0)
            if message_id:
                edit_message(chat_id, message_id, f"<b>✖️ Ответ на обращение #{ticket_id or '—'} отменён</b>")
            answer_callback(callback_id)
        else:
            answer_callback(callback_id)
        return
    if data == "download:installer":
        answer_callback(callback_id, "Отправляю установщик…")
        send_installer(chat_id)
        return
    answer_callback(callback_id)
    if data == "menu:main":
        show_main(chat_id, message_id or None)
    elif data == "faq:menu":
        show_faq_menu(chat_id, message_id or None)
    elif data.startswith("faq:cat:"):
        show_faq_category(chat_id, data.split("faq:cat:", 1)[1], message_id or None)
    elif data.startswith("faq:item:"):
        item = find_faq(data.split("faq:item:", 1)[1])
        if item:
            show_faq_item(chat_id, item, message_id or None)
        else:
            show_faq_menu(chat_id, message_id or None)
    elif data == "bug:start":
        show_categories(chat_id, message_id or None)
    elif data.startswith("cat:"):
        key = data.split("cat:", 1)[1]
        start_new_ticket_prompt(chat_id, key if key in CATEGORY_LABELS else "other", message_id or None)
    elif data == "tickets:list" or data.startswith("tickets:list:"):
        try:
            page = int(data.split(":", 2)[2]) if data.startswith("tickets:list:") else 0
        except ValueError:
            page = 0
        show_tickets(chat_id, message_id or None, page)
    elif data.startswith("ticket:view:"):
        try:
            ticket_id = int(data.split("ticket:view:", 1)[1])
        except ValueError:
            ticket_id = 0
        if ticket_id:
            show_ticket_thread(chat_id, ticket_id, message_id or None, admin_view=False)
        else:
            show_tickets(chat_id, message_id or None, 0)
    elif data.startswith("ticket:reply:"):
        try:
            ticket_id = int(data.split("ticket:reply:", 1)[1])
        except ValueError:
            ticket_id = 0
        if ticket_id:
            start_reply_prompt(chat_id, ticket_id, message_id or None)
        else:
            show_main(chat_id, message_id or None)


def handle_message(message: dict[str, Any]) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return
    message_id = int(message.get("message_id") or 0)
    text = str(message.get("text") or "").strip()
    if not text:
        delete_message(chat_id, message_id)
        show_screen(chat_id, f"<b>Понимаю только текст</b>\n{DIVIDER}\n<i>Напишите вопрос текстом.</i>", main_keyboard(), get_ui(chat_id)["message_id"] or None)
        return
    username = str((message.get("from") or {}).get("username") or (message.get("from") or {}).get("first_name") or "пользователь")
    if handle_admin_pending(chat_id, text, message_id):
        return
    if handle_admin_command(chat_id, text, message_id):
        return
    cmd = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
    if cmd in {"/start", "/menu"}:
        show_main(chat_id, get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return
    if cmd == "/help":
        show_screen(chat_id, HELP_TEXT, [[{"text": "🏠 В меню", "callback_data": "menu:main"}]], get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return
    if cmd in {"/download", "/launcher"}:
        delete_message(chat_id, message_id)
        send_installer(chat_id)
        return
    if cmd == "/faq":
        show_faq_menu(chat_id, get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return
    if cmd == "/bug":
        show_categories(chat_id, get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return
    if cmd == "/cancel":
        show_main(chat_id, get_ui(chat_id)["message_id"] or None)
        delete_message(chat_id, message_id)
        return
    if cmd == "/status":
        parts = text.split(maxsplit=1)
        try:
            ticket_id = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            ticket_id = 0
        row = get_ticket(ticket_id) if ticket_id else None
        delete_message(chat_id, message_id)
        if not row or (str(row["chat_id"]) != str(chat_id) and not is_admin(chat_id)):
            show_screen(chat_id, f"<b>Обращение не найдено</b>\n{DIVIDER}\n<i>Проверьте номер.</i>", [[{"text": "🏠 В меню", "callback_data": "menu:main"}]], get_ui(chat_id)["message_id"] or None)
            return
        category = str(row["category"] or "📌 Другое")
        show_screen(
            chat_id,
            f"<b>📋 Обращение #{row['id']}</b>\n{DIVIDER}\n<b>Статус:</b> {status_icon(str(row['status']))} {status_label(str(row['status']))}\n<b>Тема:</b> {html_escape(category)}\n<b>Создано:</b> {html_escape(row['created_at'])}",
            [
                [{"text": "📂 Открыть обращение", "callback_data": f"ticket:view:{row['id']}"}],
                [{"text": "✉️ Написать в поддержку", "callback_data": "bug:start"}],
                [{"text": "🏠 В меню", "callback_data": "menu:main"}],
            ],
            get_ui(chat_id)["message_id"] or None,
        )
        return
    handle_plain_text(chat_id, username, text, message_id)


OFFSET = 0


def poll_loop() -> None:
    global OFFSET
    log("Бот запущен (long polling). Остановить: Ctrl+C.")
    while True:
        try:
            response = requests.get(
                f"{API_BASE}/getUpdates",
                params={"offset": OFFSET, "timeout": POLL_TIMEOUT},
                timeout=POLL_TIMEOUT + 10,
            )
            data = response.json()
            if not data.get("ok"):
                log(f"getUpdates: {html_escape(data.get('description') or 'ошибка')[:160]}")
                time.sleep(3)
                continue
            for update in data.get("result", []):
                OFFSET = max(OFFSET, int(update.get("update_id", 0)) + 1)
                try:
                    if "message" in update:
                        handle_message(update["message"])
                    elif "callback_query" in update:
                        handle_callback(update["callback_query"])
                except Exception as exc:  # noqa: BLE001
                    log(f"Ошибка обработки обновления: {type(exc).__name__}: {html_escape(exc)[:160]}")
        except requests.RequestException as exc:
            log(f"Нет связи с Telegram: {type(exc).__name__}")
            time.sleep(5)
        except KeyboardInterrupt:
            log("Остановлено пользователем.")
            return


def main() -> int:
    if not TOKEN:
        print("Не задан TELEGRAM_BOT_TOKEN. Получите токен у @BotFather и задайте в .env.", file=sys.stderr)
        return 2
    init_db()
    if not ADMIN_CHAT_ID:
        print("ВНИМАНИЕ: SUPPORT_ADMIN_CHAT_ID не задан — обращения не будут пересылаться администратору.", file=sys.stderr)
    poll_loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
