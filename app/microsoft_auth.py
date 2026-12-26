"""Вход в Minecraft Java Edition через официальный Microsoft OAuth 2.0 Device Code Flow.

Пароль Microsoft вводится только на сайте Microsoft и никогда не попадает в лаунчер.
Токены хранятся в зашифрованном виде через Windows DPAPI и не возвращаются в интерфейс.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import requests

from . import __version__
from .util import now_ts

DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
XBL_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN_URL = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"
MC_ENTITLEMENTS_URL = "https://api.minecraftservices.com/entitlements/mcstore"
SCOPE = "XboxLive.signin offline_access"
USER_AGENT = f"MiniLauncher/{__version__} (+local Minecraft launcher; Windows)"
REQUEST_TIMEOUT = 20
DEVICE_VERIFY_URI = "https://microsoft.com/devicelogin"


class MicrosoftAuthError(Exception):
    """Понятная пользователю ошибка входа Microsoft."""


def _safe_detail(text: Any, limit: int = 260) -> str:
    value = str(text or "").strip().replace("\n", " ").replace("\r", " ")
    return value[:limit]


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _data_blob(data: bytes) -> tuple[_DataBlob, Any]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    return blob, buf


def _dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise MicrosoftAuthError("Хранилище входа Microsoft поддерживается только в Windows.")
    in_blob, _buf = _data_blob(data)
    out_blob = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
    )
    if not ok:
        raise MicrosoftAuthError("Не удалось зашифровать данные входа Microsoft (DPAPI).")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise MicrosoftAuthError("Хранилище входа Microsoft поддерживается только в Windows.")
    in_blob, _buf = _data_blob(data)
    out_blob = _DataBlob()
    descr = wintypes.LPWSTR()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), ctypes.byref(descr), None, None, None, 0x01, ctypes.byref(out_blob)
    )
    if descr:
        kernel32.LocalFree(descr)
    if not ok:
        raise MicrosoftAuthError("Не удалось расшифровать сохранённый вход Microsoft.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class MicrosoftAuth:
    def __init__(self, store):
        self.store = store
        self.auth_dir: Path = Path(store.data_dir) / "auth"
        self.account_path: Path = self.auth_dir / "microsoft-account.dat"
        self._lock = threading.RLock()
        self._pending: dict[str, Any] | None = None
        self._account: dict[str, Any] | None = None
        self._load_account_from_disk()

    # ---------------------------------------------------------------- настройки / хранилище
    def client_id(self) -> str:
        value = str(self.store.settings.get("ms_client_id") or "").strip()
        if value:
            return value
        return str(os.environ.get("MINI_LAUNCHER_MS_CLIENT_ID") or "").strip()

    def _require_client_id(self) -> str:
        client_id = self.client_id()
        if not client_id:
            raise MicrosoftAuthError(
                "Не указан Client ID приложения Microsoft. Откройте «Настройки → Аккаунт Microsoft → Настройка для владельца лаунчера» и вставьте Client ID."
            )
        if len(client_id) < 8 or len(client_id) > 120:
            raise MicrosoftAuthError("Client ID приложения Microsoft выглядит некорректно. Проверьте значение в настройках входа.")
        return client_id

    def _load_account_from_disk(self) -> dict[str, Any] | None:
        try:
            if not self.account_path.is_file():
                return None
            raw = self.account_path.read_bytes()
            decoded = json.loads(_dpapi_unprotect(raw).decode("utf-8"))
            if not isinstance(decoded, dict) or not decoded.get("id") or not decoded.get("name"):
                return None
            self._account = decoded
            return decoded
        except Exception:
            return None

    def _save_account(self, account: dict[str, Any]) -> None:
        self.auth_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(account, ensure_ascii=False).encode("utf-8")
        encrypted = _dpapi_protect(payload)
        tmp = self.account_path.with_suffix(".tmp")
        tmp.write_bytes(encrypted)
        os.replace(tmp, self.account_path)
        self._account = dict(account)

    def _clear_account(self) -> None:
        self._account = None
        try:
            if self.account_path.exists():
                self.account_path.unlink()
        except OSError:
            pass

    def _safe_account(self, account: dict[str, Any] | None) -> dict[str, Any] | None:
        if not account:
            return None
        expires_at = int(float(account.get("mc_expires_at") or 0))
        return {
            "id": str(account.get("id") or ""),
            "name": str(account.get("name") or ""),
            "connected": True,
            "expires_at": expires_at,
            "needs_refresh": expires_at <= time.time() + 60,
        }

    def _pending_public(self) -> dict[str, Any] | None:
        pending = self._pending
        if not pending:
            return None
        left = max(0, int(pending["expires_at"] - time.time()))
        if left <= 0:
            self._pending = None
            return None
        return {
            "user_code": pending["user_code"],
            "verification_uri": pending["verification_uri"],
            "expires_in": left,
            "message": f"Откройте {pending['verification_uri']} и введите код {pending['user_code']}",
        }

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            if self._account is None:
                self._load_account_from_disk()
            return {
                "configured": bool(self.client_id()),
                "account": self._safe_account(self._account),
                "pending": self._pending_public(),
            }

    # ---------------------------------------------------------------- HTTP-ошибки
    @staticmethod
    def _json_or_empty(response: requests.Response) -> dict[str, Any]:
        try:
            data = response.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = requests.post(
                url,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise MicrosoftAuthError(f"Нет соединения с сервисами Microsoft: {_safe_detail(exc)}") from exc
        return {"status": response.status_code, "data": self._json_or_empty(response), "response": response}

    def _get_json(self, url: str, access_token: str) -> dict[str, Any]:
        try:
            response = requests.get(
                url,
                headers={"Authorization": f"Bearer {access_token}", "User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise MicrosoftAuthError(f"Нет соединения с сервисами Minecraft: {_safe_detail(exc)}") from exc
        return {"status": response.status_code, "data": self._json_or_empty(response), "response": response}

    # ---------------------------------------------------------------- Device Code Flow
    def start_device_flow(self) -> dict[str, Any]:
        client_id = self._require_client_id()
        try:
            response = requests.post(
                DEVICE_CODE_URL,
                data={"client_id": client_id, "scope": SCOPE},
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise MicrosoftAuthError(f"Не удалось связаться с Microsoft: {_safe_detail(exc)}") from exc
        data = self._json_or_empty(response)
        if response.status_code >= 400 or not data.get("device_code") or not data.get("user_code"):
            error = str(data.get("error") or "")
            description = _safe_detail(data.get("error_description") or error or f"HTTP {response.status_code}")
            if error == "invalid_client" or "AADSTS700016" in description or "invalid client" in description.lower():
                raise MicrosoftAuthError("Microsoft не принял Client ID приложения. Проверьте Client ID в настройках входа.")
            raise MicrosoftAuthError(f"Microsoft не выдал код входа: {description}")
        interval = max(5, int(data.get("interval") or 5))
        expires_in = max(60, int(data.get("expires_in") or 900))
        now = time.time()
        verification_uri = str(
            data.get("verification_uri") or data.get("verification_url") or DEVICE_VERIFY_URI
        )
        pending = {
            "device_code": str(data["device_code"]),
            "client_id": client_id,
            "user_code": str(data["user_code"]),
            "verification_uri": verification_uri,
            "interval": interval,
            "expires_at": now + expires_in,
            "next_poll_at": now,
        }
        with self._lock:
            self._pending = pending
            return self._pending_public() or {}

    def cancel_login(self) -> None:
        with self._lock:
            self._pending = None

    def poll_device_flow(self) -> dict[str, Any]:
        with self._lock:
            pending = self._pending
            if not pending:
                return {"status": "idle"}
            now = time.time()
            if now >= pending["expires_at"]:
                self._pending = None
                return {"status": "error", "error": "Код входа Microsoft истёк. Начните вход заново."}
            if now < pending["next_poll_at"]:
                return {"status": "pending", "retry_after": max(1, int(pending["next_poll_at"] - now))}
            pending["next_poll_at"] = now + pending["interval"]
            device_code = pending["device_code"]
            client_id = pending["client_id"]
            interval = pending["interval"]
        try:
            response = requests.post(
                TOKEN_URL,
                data={
                    "client_id": client_id,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": device_code,
                    "scope": SCOPE,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            with self._lock:
                if self._pending:
                    self._pending["next_poll_at"] = time.time() + interval
            return {"status": "pending", "retry_after": interval, "error": _safe_detail(exc)}
        data = self._json_or_empty(response)
        error = str(data.get("error") or "")
        if error == "authorization_pending":
            return {"status": "pending", "retry_after": interval}
        if error == "slow_down":
            with self._lock:
                if self._pending:
                    self._pending["interval"] = interval + 5
                    self._pending["next_poll_at"] = time.time() + interval + 5
            return {"status": "pending", "retry_after": interval + 5}
        if error == "authorization_declined":
            with self._lock:
                self._pending = None
            return {"status": "error", "error": "Вход через Microsoft отменён в браузере."}
        if error == "expired_token":
            with self._lock:
                self._pending = None
            return {"status": "error", "error": "Код входа Microsoft истёк. Начните вход заново."}
        if error:
            with self._lock:
                self._pending = None
            description = _safe_detail(data.get("error_description") or error)
            if "AADSTS700016" in description or "invalid_client" in description.lower():
                return {"status": "error", "error": "Microsoft не принял Client ID приложения. Проверьте Client ID."}
            return {"status": "error", "error": f"Вход Microsoft не удался: {description}"}
        ms_access_token = str(data.get("access_token") or "")
        refresh_token = str(data.get("refresh_token") or "")
        if not ms_access_token or not refresh_token:
            with self._lock:
                self._pending = None
            return {"status": "error", "error": "Microsoft не выдал токены входа. Попробуйте ещё раз."}
        try:
            account = self._exchange_ms_token(ms_access_token)
        except MicrosoftAuthError as exc:
            with self._lock:
                self._pending = None
            return {"status": "error", "error": str(exc)}
        account["refresh_token"] = refresh_token
        account["created_at"] = int(now_ts())
        account["updated_at"] = int(now_ts())
        try:
            self._save_account(account)
        except MicrosoftAuthError as exc:
            with self._lock:
                self._pending = None
            return {"status": "error", "error": str(exc)}
        with self._lock:
            self._pending = None
            self.store.save_settings({"auth_mode": "microsoft"})
            return {
                "status": "ok",
                "account": self._safe_account(account),
                "auth": self.get_state(),
                "settings": dict(self.store.settings),
            }

    # ---------------------------------------------------------------- Xbox / Minecraft
    def _exchange_ms_token(self, ms_access_token: str) -> dict[str, Any]:
        # 1. Xbox Live
        xbl = self._post_json(
            XBL_URL,
            {
                "Properties": {
                    "AuthMethod": "RPS",
                    "SiteName": "user.auth.xboxlive.com",
                    "RpsTicket": f"d={ms_access_token}",
                },
                "RelyingParty": "http://auth.xboxlive.com",
                "TokenType": "JWT",
            },
        )
        xbl_data = xbl["data"]
        if xbl["status"] >= 400 or "Token" not in xbl_data:
            raise MicrosoftAuthError("Не удалось войти в Xbox Live. Проверьте аккаунт Microsoft и попробуйте снова.")
        xbl_token = str(xbl_data["Token"])
        try:
            userhash = str(xbl_data["DisplayClaims"]["xui"][0]["uhs"])
        except (KeyError, IndexError, TypeError) as exc:
            raise MicrosoftAuthError("Microsoft вернул неожиданный ответ Xbox Live.") from exc

        # 2. XSTS
        xsts = self._post_json(
            XSTS_URL,
            {
                "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
                "RelyingParty": "rp://api.minecraftservices.com/",
                "TokenType": "JWT",
            },
        )
        xsts_data = xsts["data"]
        if xsts["status"] >= 400 or "Token" not in xsts_data:
            xerr = xsts_data.get("XErr")
            if str(xerr) == "2148916233":
                raise MicrosoftAuthError(
                    "У этого аккаунта Microsoft нет профиля Xbox. Войдите в Minecraft через официальный лаунчер или создайте профиль Xbox и повторите вход."
                )
            if str(xerr) == "2148916238":
                raise MicrosoftAuthError(
                    "Это детский аккаунт Microsoft. Для входа нужно разрешение взрослого в семейной группе Xbox."
                )
            if str(xerr) == "2148916227":
                raise MicrosoftAuthError("Аккаунт Xbox заблокирован. Войдите в учётную запись Xbox, чтобы узнать причину.")
            if str(xerr) == "2148916235":
                raise MicrosoftAuthError("Xbox Live недоступен для региона этого аккаунта Microsoft.")
            raise MicrosoftAuthError("Xbox не разрешил вход в Minecraft. Проверьте аккаунт Microsoft и повторите попытку.")
        xsts_token = str(xsts_data["Token"])

        # 3. Minecraft Services
        mc_login = self._post_json(
            MC_LOGIN_URL,
            {"identityToken": f"XBL3.0 x={userhash};{xsts_token}"},
        )
        mc_data = mc_login["data"]
        mc_access_token = str(mc_data.get("access_token") or "")
        if mc_login["status"] >= 400 or not mc_access_token:
            raise MicrosoftAuthError(
                "Microsoft не разрешил вход в Minecraft Services. Убедитесь, что аккаунт имеет доступ к Minecraft Java Edition."
            )

        # 4. Профиль и проверка владения игрой
        profile = self._get_json(MC_PROFILE_URL, mc_access_token)
        prof = profile["data"]
        if profile["status"] == 404 or prof.get("error") == "NOT_FOUND":
            raise MicrosoftAuthError("На этом аккаунте Microsoft не найден купленный Minecraft Java Edition.")
        if profile["status"] >= 400 or not prof.get("id") or not prof.get("name"):
            raise MicrosoftAuthError("Не удалось получить профиль Minecraft. Попробуйте войти ещё раз.")

        ent = self._get_json(MC_ENTITLEMENTS_URL, mc_access_token)
        ent_data = ent["data"]
        items = ent_data.get("items") if isinstance(ent_data, dict) else None
        owned_names = {str(item.get("name") or "") for item in items} if isinstance(items, list) else set()
        if ent["status"] >= 400:
            raise MicrosoftAuthError("Не удалось проверить владение Minecraft на этом аккаунте. Попробуйте ещё раз.")
        if not (owned_names & {"game_minecraft", "product_minecraft"}):
            raise MicrosoftAuthError("На этом аккаунте Microsoft не найден купленный Minecraft Java Edition.")

        expires_in = max(60, int(mc_data.get("expires_in") or 86400))
        return {
            "id": str(prof["id"]),
            "name": str(prof["name"]),
            "mc_access_token": mc_access_token,
            "mc_expires_at": int(time.time()) + expires_in,
        }

    # ---------------------------------------------------------------- refresh / launch
    def ensure_account(self) -> dict[str, Any]:
        with self._lock:
            account = self._account or self._load_account_from_disk()
            if not account:
                raise MicrosoftAuthError(
                    "Лицензионный аккаунт Microsoft не подключён. Откройте «Настройки → Аккаунт Microsoft» и войдите."
                )
            if float(account.get("mc_expires_at") or 0) > time.time() + 60 and account.get("mc_access_token"):
                return dict(account)
            client_id = self._require_client_id()
            refresh_token = str(account.get("refresh_token") or "")
            if not refresh_token:
                self._clear_account()
                self.store.save_settings({"auth_mode": "offline"})
                raise MicrosoftAuthError("Сессия Microsoft недействительна. Войдите через Microsoft заново в настройках.")
            try:
                response = requests.post(
                    TOKEN_URL,
                    data={
                        "client_id": client_id,
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "scope": SCOPE,
                    },
                    headers={"User-Agent": USER_AGENT},
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException as exc:
                raise MicrosoftAuthError(f"Не удалось обновить вход Microsoft: {_safe_detail(exc)}") from exc
            data = self._json_or_empty(response)
            if response.status_code >= 400 or not data.get("access_token"):
                self._clear_account()
                self.store.save_settings({"auth_mode": "offline"})
                raise MicrosoftAuthError("Сессия Microsoft истекла. Войдите через Microsoft заново в настройках.")
            try:
                fresh = self._exchange_ms_token(str(data["access_token"]))
            except MicrosoftAuthError:
                raise
            fresh["refresh_token"] = str(data.get("refresh_token") or refresh_token)
            fresh["created_at"] = int(account.get("created_at") or now_ts())
            fresh["updated_at"] = int(now_ts())
            self._save_account(fresh)
            return dict(fresh)

    def logout(self) -> dict[str, Any]:
        with self._lock:
            self._pending = None
            self._clear_account()
            self.store.save_settings({"auth_mode": "offline"})
            return {"auth": self.get_state(), "settings": dict(self.store.settings)}
