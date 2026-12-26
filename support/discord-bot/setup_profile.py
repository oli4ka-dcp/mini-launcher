"""Оформление профиля Discord-бота поддержки: описание приложения и аватар."""
from __future__ import annotations

import base64
import sys
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ENV_PATH = HERE / ".env"
AVATAR_PATH = HERE / "avatar.png"
API = "https://discord.com/api/v10"

DESCRIPTION = (
    "Официальный бот поддержки Мини-Лаунчера: частые вопросы, обращения в приватных "
    "каналах и установщик лаунчера. Команды: /support — меню поддержки, /faq — частые "
    "вопросы, /tickets — обращения для администраторов."
)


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


def call(headers: dict[str, str], method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    try:
        response = requests.request(method, API + path, headers=headers, json=payload, timeout=30)
    except requests.RequestException as exc:
        return 0, {"message": f"{type(exc).__name__}: {exc}"}
    try:
        data = response.json()
    except ValueError:
        data = {"message": response.text[:300]}
    return response.status_code, data if isinstance(data, dict) else {"data": data}


def main() -> int:
    env = load_env(ENV_PATH)
    token = env.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        print("Не задан DISCORD_BOT_TOKEN в support/discord-bot/.env", file=sys.stderr)
        return 2
    headers = {"Authorization": f"Bot {token}", "User-Agent": "MiniLauncherSupport/1.0"}

    status, me = call(headers, "GET", "/users/@me")
    if status != 200:
        print(f"Не удалось получить профиль бота: HTTP {status} {str(me.get('message') or me)[:200]}")
        return 1
    print(f"Бот: {me.get('username')} (ID {me.get('id')})")

    status, user_patch = call(headers, "PATCH", "/users/@me", {"username": str(me.get("username") or "Поддержка MiniLauncher")})
    if status == 200:
        print("Имя профиля: OK" if not user_patch.get("username") else f"Имя профиля: {user_patch.get('username')}")
    else:
        print(f"Имя профиля: не изменено (HTTP {status}: {str(user_patch.get('message') or user_patch)[:160]})")

    if AVATAR_PATH.is_file():
        encoded = base64.b64encode(AVATAR_PATH.read_bytes()).decode("ascii")
        status, data = call(headers, "PATCH", "/users/@me", {"avatar": f"data:image/png;base64,{encoded}"})
        if status == 200:
            print("Аватар: OK" if data.get("avatar") else "Аватар: запрос принят")
        else:
            print(f"Аватар: ошибка (HTTP {status}: {str(data.get('message') or data)[:200]})")
            print("Можно загрузить вручную: Discord Developer Portal → General Information → App Icon / Rich Presence Asset")
    else:
        print(f"Файл аватарки не найден: {AVATAR_PATH}")

    status, data = call(headers, "PATCH", "/applications/@me", {"description": DESCRIPTION})
    if status == 200:
        print("Описание приложения: OK" if data.get("description") == DESCRIPTION else f"Описание приложения: {str(data.get('description') or '')[:120]}")
    else:
        print(f"Описание приложения: ошибка (HTTP {status}: {str(data.get('message') or data)[:200]})")
        print("Описание можно указать вручную: Discord Developer Portal → General Information → Description")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
