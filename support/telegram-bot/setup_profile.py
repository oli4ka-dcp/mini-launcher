"""Оформление профиля Telegram-бота поддержки: описание, команды и аватар."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ENV_PATH = HERE / ".env"
AVATAR_PATH = HERE / "avatar.jpg"

SHORT_DESCRIPTION = "Поддержка Мини-Лаунчера: установка, моды, серверы, FAQ и обращения."
DESCRIPTION = (
    "Официальный бот поддержки Мини-Лаунчера.\n\n"
    "Поможем с установкой и запуском, модами и ресурспаками, серверами, скинами и темами. "
    "Здесь можно скачать актуальный установщик, найти ответы в частых вопросах и написать "
    "обращение администратору — ответ придёт в этот чат.\n\n"
    "Пароль Microsoft и коды входа не отправляйте."
)
COMMANDS = [
    {"command": "start", "description": "Открыть меню"},
    {"command": "faq", "description": "Частые вопросы"},
    {"command": "bug", "description": "Написать в поддержку"},
    {"command": "download", "description": "Скачать лаунчер"},
    {"command": "status", "description": "Статус обращения"},
    {"command": "help", "description": "Помощь"},
]


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def call(base: str, method: str, *, data: dict | None = None, files: dict | None = None) -> dict:
    response = requests.post(f"{base}{method}", data=data, files=files, timeout=40)
    try:
        payload = response.json()
    except ValueError:
        return {"ok": False, "description": f"HTTP {response.status_code}: не JSON"}
    if not isinstance(payload, dict):
        return {"ok": False, "description": "некорректный ответ"}
    return payload


def show_result(label: str, result: dict) -> None:
    if result.get("ok"):
        print(f"{label}: OK")
    else:
        print(f"{label}: ошибка — {str(result.get('description') or result)[:200]}")


def main() -> int:
    env = load_env(ENV_PATH)
    token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Не задан TELEGRAM_BOT_TOKEN в support/telegram-bot/.env", file=sys.stderr)
        return 2
    base = f"https://api.telegram.org/bot{token}/"

    me = call(base, "getMe")
    if not me.get("ok"):
        show_result("getMe", me)
        return 1
    username = (me.get("result") or {}).get("username") or "—"
    print(f"Бот: @{username}")

    show_result("setMyShortDescription", call(base, "setMyShortDescription", data={"short_description": SHORT_DESCRIPTION}))
    show_result("setMyDescription", call(base, "setMyDescription", data={"description": DESCRIPTION}))
    show_result(
        "setMyCommands",
        call(
            base,
            "setMyCommands",
            data={"commands": json.dumps(COMMANDS, ensure_ascii=False), "scope": json.dumps({"type": "default"})},
        ),
    )
    show_result("setChatMenuButton", call(base, "setChatMenuButton", data={"menu_button": json.dumps({"type": "commands"})}))

    if AVATAR_PATH.is_file():
        with AVATAR_PATH.open("rb") as photo:
            photo_payload = {"type": "static", "photo": "attach://avatar"}
            result = call(
                base,
                "setMyProfilePhoto",
                data={"photo": json.dumps(photo_payload)},
                files={"avatar": ("avatar.jpg", photo, "image/jpeg")},
            )
        if result.get("ok"):
            print("setMyProfilePhoto: OK")
        else:
            print(f"setMyProfilePhoto: ошибка — {str(result.get('description') or result)[:200]}")
            print("Аватар можно загрузить вручную: @BotFather → /setuserpic → выбрать бота → отправить support/telegram-bot/avatar.jpg")
    else:
        print(f"Файл аватарки не найден: {AVATAR_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
