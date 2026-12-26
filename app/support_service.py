"""Поддержка из лаунчера: локальный Telegram-бот и резервная отправка в Telegram."""
from __future__ import annotations

import html
import json
import os
import platform
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from . import __version__


class SupportError(Exception):
    """Понятная пользователю ошибка поддержки."""


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            values[key] = value.strip().strip('"').strip("'")
    return values


class SupportService:
    """Поддержка лаунчера.

    Основной режим — локальный бот поддержки (HTTP на 127.0.0.1:8787), который
    принимает сообщения, пересылает их администратору в Telegram и отдаёт ответы
    администратора обратно в лаунчер. Если бот выключен, но есть токен бота и
    chat_id администратора, сообщение отправляется напрямую в Telegram (без ответа
    в лаунчере).
    """

    def __init__(self, store):
        self.store = store
        self.support_dir: Path = Path(store.data_dir) / "support"
        self.history_path: Path = self.support_dir / "history.json"
        self.client_id_path: Path = self.support_dir / "client_id.txt"
        self._client_id_cache = ""

    # ------------------------------------------------------------------ конфигурация
    def _candidate_env_paths(self) -> list[Path]:
        paths: list[Path] = [Path(self.store.data_dir) / ".env"]
        if getattr(sys, "frozen", False):
            try:
                paths.append(Path(sys.executable).resolve().parent / ".env")
            except OSError:
                pass
        paths.append(Path.cwd() / ".env")
        paths.append(Path(__file__).resolve().parent.parent / "support" / "telegram-bot" / ".env")
        seen: set[str] = set()
        unique: list[Path] = []
        for path in paths:
            key = str(path.resolve()) if path.exists() else str(path)
            if key not in seen:
                seen.add(key)
                unique.append(path)
        return unique

    def _config(self) -> dict[str, Any]:
        values = {
            "token": str(os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip(),
            "admin": str(os.environ.get("SUPPORT_ADMIN_CHAT_ID") or "").strip(),
            "api_url": str(os.environ.get("SUPPORT_API_URL") or "").strip(),
            "api_key": str(os.environ.get("SUPPORT_API_KEY") or "").strip(),
        }
        keys = {"token": "TELEGRAM_BOT_TOKEN", "admin": "SUPPORT_ADMIN_CHAT_ID", "api_url": "SUPPORT_API_URL", "api_key": "SUPPORT_API_KEY"}
        for path in self._candidate_env_paths():
            file_values = _read_env_file(path)
            for field, env_name in keys.items():
                if not values[field]:
                    values[field] = str(file_values.get(env_name) or "").strip()
            if all(values.values()):
                break
        if not values["api_url"]:
            values["api_url"] = "http://127.0.0.1:8787"
        values["api_url"] = values["api_url"].rstrip("/")
        return values

    def _headers(self, cfg: dict[str, Any]) -> dict[str, str]:
        return {"X-Support-Key": cfg["api_key"]} if cfg.get("api_key") else {}

    # ------------------------------------------------------------------ клиент и история
    def _client_id(self) -> str:
        if self._client_id_cache:
            return self._client_id_cache
        try:
            raw = self.client_id_path.read_text(encoding="utf-8").strip()
        except OSError:
            raw = ""
        if not raw:
            raw = uuid.uuid4().hex
            try:
                self.support_dir.mkdir(parents=True, exist_ok=True)
                self.client_id_path.write_text(raw + "\n", encoding="utf-8")
            except OSError:
                pass
        self._client_id_cache = raw
        return raw

    def _read_history(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self.history_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        result: list[dict[str, Any]] = []
        for item in raw[-100:]:
            if not isinstance(item, dict) or not item.get("text"):
                continue
            record: dict[str, Any] = {
                "id": str(item.get("id") or ""),
                "text": str(item.get("text") or ""),
                "contact": str(item.get("contact") or ""),
                "created_at": int(item.get("created_at") or 0),
                "status": "sent" if item.get("status") == "sent" else "error",
                "error": str(item.get("error") or ""),
            }
            if item.get("ticket_id"):
                record["ticket_id"] = int(item.get("ticket_id") or 0)
            result.append(record)
        return result

    def _save_history(self, history: list[dict[str, Any]]) -> None:
        try:
            self.support_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(history[-200:], ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.history_path)
        except OSError:
            pass

    def _append_history(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        history = self._read_history()
        history.append(record)
        self._save_history(history)
        return self._read_history()

    def _legacy_messages(self) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for rec in self._read_history():
            messages.append({
                "id": f"local-{rec.get('id') or len(messages)}",
                "sender": "user",
                "text": rec.get("text") or "",
                "created_at": rec.get("created_at") or 0,
                "status": rec.get("status") or "sent",
            })
        return messages

    def _normalize_messages(self, raw: Any) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if not isinstance(raw, list):
            return result
        for item in raw:
            if not isinstance(item, dict) or not item.get("text"):
                continue
            sender = str(item.get("sender") or "user")
            if sender not in ("user", "admin", "system"):
                sender = "user"
            result.append({
                "id": f"bot-{item.get('id')}",
                "sender": sender,
                "text": str(item.get("text") or ""),
                "created_at": item.get("created_at") or "",
                "status": "sent",
            })
        return result

    def _load_faq(self) -> list[dict[str, str]]:
        candidates = [
            Path(__file__).resolve().parent.parent / "support" / "telegram-bot" / "faq.json",
            Path.cwd() / "support" / "telegram-bot" / "faq.json",
        ]
        data: Any = None
        for path in candidates:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if not isinstance(data, list):
            return []
        result: list[dict[str, str]] = []
        for item in data:
            if isinstance(item, dict) and item.get("id") and item.get("title") and item.get("answer"):
                result.append({"id": str(item["id"]), "title": str(item["title"]), "answer": str(item["answer"])})
        return result

    # ------------------------------------------------------------------ локальный бот
    def _health(self, api_url: str) -> bool:
        try:
            response = requests.get(f"{api_url}/health", timeout=1.5)
            data = response.json()
            return bool(response.ok and data.get("ok") and data.get("service") == "mini-launcher-support")
        except (requests.RequestException, ValueError):
            return False

    def _bot_thread(self, cfg: dict[str, Any], ticket_id: int = 0) -> dict[str, Any]:
        params: dict[str, Any] = {"client_id": self._client_id()}
        if ticket_id:
            params["ticket_id"] = int(ticket_id)
        try:
            response = requests.get(f"{cfg['api_url']}/api/support/state", headers=self._headers(cfg), params=params, timeout=5)
        except requests.RequestException as exc:
            raise SupportError("Бот поддержки не отвечает. Проверьте, что он запущен.") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise SupportError("Бот поддержки вернул некорректный ответ.") from exc
        if response.status_code == 401:
            raise SupportError("Бот поддержки отклонил запрос: проверьте SUPPORT_API_KEY в .env.")
        if not response.ok or not data.get("ok"):
            raise SupportError(str(data.get("error") or "Бот поддержки вернул ошибку."))
        return data

    def _state_payload(self, ticket: Any, messages: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        return {"ticket": ticket if isinstance(ticket, dict) else None, "messages": messages, **extra}

    # ------------------------------------------------------------------ API
    def get_state(self) -> dict[str, Any]:
        cfg = self._config()
        bot_online = self._health(cfg["api_url"])
        direct_available = bool(cfg["token"] and cfg["admin"])
        ticket: Any = None
        messages: list[dict[str, Any]] = []
        error = ""
        if bot_online:
            try:
                data = self._bot_thread(cfg)
                ticket = data.get("ticket")
                messages = self._normalize_messages(data.get("messages"))
            except SupportError as exc:
                error = str(exc)
        if ticket is None:
            messages = self._legacy_messages()
        return {
            "configured": bool(bot_online or direct_available),
            "bot_online": bot_online,
            "bot_url": cfg["api_url"],
            "direct_available": direct_available,
            "ticket": ticket,
            "messages": messages,
            "faq": self._load_faq(),
            "error": error,
        }

    def get_thread(self, ticket_id: int = 0) -> dict[str, Any]:
        cfg = self._config()
        bot_online = self._health(cfg["api_url"])
        if not bot_online:
            return {"bot_online": False, "ticket": None, "messages": self._legacy_messages(), "error": ""}
        try:
            data = self._bot_thread(cfg, int(ticket_id or 0))
        except SupportError as exc:
            if ticket_id:
                try:
                    data = self._bot_thread(cfg, 0)
                except SupportError as exc2:
                    return {"bot_online": False, "ticket": None, "messages": self._legacy_messages(), "error": str(exc2)}
            else:
                return {"bot_online": False, "ticket": None, "messages": self._legacy_messages(), "error": str(exc)}
        ticket = data.get("ticket")
        messages = self._normalize_messages(data.get("messages"))
        if ticket is None and not ticket_id:
            messages = self._legacy_messages()
        return {"bot_online": True, "ticket": ticket, "messages": messages, "error": ""}

    def send_message(self, payload: dict[str, Any] | None) -> dict[str, Any]:
        payload = payload or {}
        text = str(payload.get("text") or "").strip()
        contact = str(payload.get("contact") or "").strip()[:120]
        try:
            ticket_id = int(payload.get("ticket_id") or 0)
        except (TypeError, ValueError):
            ticket_id = 0
        if not text:
            raise SupportError("Напишите вопрос перед отправкой.")
        if len(text) > 2000:
            raise SupportError("Сообщение слишком длинное — максимум 2000 символов.")

        cfg = self._config()
        user = str(self.store.settings.get("nickname") or "Steve")
        active_id = str(self.store.settings.get("active_instance") or "")
        instance_line = ""
        if active_id:
            try:
                inst = self.store.get_instance(active_id)
                if inst:
                    instance_line = f"{inst.get('name') or '—'} · {inst.get('mc_version') or ''}".strip(" ·")
            except Exception:  # noqa: BLE001
                instance_line = ""

        response = None
        try:
            response = requests.post(
                f"{cfg['api_url']}/api/support/send",
                headers=self._headers(cfg),
                json={
                    "client_id": self._client_id(),
                    "ticket_id": ticket_id,
                    "nickname": user,
                    "text": text,
                    "contact": contact,
                    "instance": instance_line,
                    "version": __version__,
                    "os": platform.system() + " " + platform.release(),
                },
                timeout=8,
            )
        except requests.RequestException:
            response = None

        if response is not None:
            try:
                data = response.json()
            except ValueError:
                data = {}
            if response.status_code == 401:
                raise SupportError("Бот поддержки отклонил запрос: проверьте SUPPORT_API_KEY в .env.")
            if not response.ok or not data.get("ok"):
                raise SupportError(str(data.get("error") or "Бот поддержки не принял сообщение. Попробуйте ещё раз."))
            ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else None
            code = f"#{ticket['id']}" if ticket else ("SL-" + uuid.uuid4().hex[:6].upper())
            record = {
                "id": code,
                "ticket_id": int(ticket["id"]) if ticket else 0,
                "text": text,
                "contact": contact,
                "created_at": int(time.time()),
                "status": "sent",
                "error": "",
            }
            history = self._append_history(record)
            return {
                "transport": "bot",
                "ticket": ticket,
                "messages": self._normalize_messages(data.get("messages")),
                "record": record,
                "history": history,
            }

        if cfg["token"] and cfg["admin"]:
            return self._send_direct(cfg, text, contact)
        raise SupportError(
            "Бот поддержки не запущен. На компьютере администратора запустите start-bot.bat "
            "или проверьте SUPPORT_API_URL в .env."
        )

    def _send_direct(self, cfg: dict[str, Any], text: str, contact: str) -> dict[str, Any]:
        user = str(self.store.settings.get("nickname") or "Steve")
        active_id = str(self.store.settings.get("active_instance") or "")
        instance_line = ""
        if active_id:
            try:
                inst = self.store.get_instance(active_id)
                if inst:
                    instance_line = f"<b>Инстанс:</b> {html.escape(str(inst.get('name') or '—'))} · {html.escape(str(inst.get('mc_version') or ''))}"
            except Exception:  # noqa: BLE001
                instance_line = ""
        code = "SL-" + uuid.uuid4().hex[:6].upper()
        lines = [
            f"🆘 <b>Обращение из Мини-Лаунчера</b> <code>{html.escape(code)}</code>",
            f"<b>Пользователь:</b> {html.escape(user)}",
            f"<b>Версия лаунчера:</b> {html.escape(__version__)}",
            f"<b>ОС:</b> {html.escape(platform.system() + ' ' + platform.release())}",
        ]
        if contact:
            lines.append(f"<b>Контакт:</b> {html.escape(contact)}")
        if instance_line:
            lines.append(instance_line)
        lines.extend(["", html.escape(text)])
        record: dict[str, Any] = {
            "id": code,
            "text": text,
            "contact": contact,
            "created_at": int(time.time()),
            "status": "error",
            "error": "",
        }
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{cfg['token']}/sendMessage",
                json={
                    "chat_id": cfg["admin"],
                    "text": "\n".join(lines),
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=20,
            )
        except requests.RequestException:
            record["error"] = "нет соединения с Telegram"
            self._append_history(record)
            raise SupportError("Не удалось связаться с Telegram. Проверьте интернет и попробуйте ещё раз.") from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not data.get("ok"):
            record["error"] = str(data.get("description") or f"HTTP {response.status_code}")[:200]
            self._append_history(record)
            raise SupportError("Telegram не принял сообщение. Попробуйте ещё раз чуть позже.")
        record["status"] = "sent"
        history = self._append_history(record)
        return {
            "transport": "direct",
            "ticket": None,
            "messages": self._legacy_messages(),
            "record": record,
            "history": history,
        }
