"""Хранилище настроек, инстансов и установленного контента."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .util import dir_size, file_lock, load_json, now_ts, save_json

APP_DIR_NAME = "MiniLauncher"
LOADERS = ("vanilla", "fabric", "forge", "neoforge", "quilt")
ACCENTS = ["#9be564", "#6ee7d8", "#8fb8ff", "#f6b45c", "#f58ea8", "#c39bff"]
THEMES = ("cream", "graphite", "night", "forest", "sunset", "neon")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_INSTANCE_FOLDER_MAX = 48
_DUP_OPTION_KEYS = ("settings", "mods", "resourcepacks", "shaderpacks", "saves", "config", "options", "extras")
_COPY_HANDLED_DIRS = {"mods", "coremods", "resourcepacks", "texturepacks", "shaderpacks", "saves", "config", "defaultconfigs"}
_COPY_EXCLUDED_DIRS = {"versions", "libraries", "assets", "runtime", "logs", "crash-reports", "cache", ".cache", ".fabric", "debug", ".mixin.out", ".replay_cache", ".physics_mod_cache", "downloads", "backups", "replay_recordings", "replay_videos"}


def _clean_avatar(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > 400_000:
        raise ValueError("Аватарка слишком большая")
    if re.match(r"^data:image/(png|jpe?g|webp);base64,[A-Za-z0-9+/=\s]+$", text):
        return text
    if re.match(r"^assets/avatars/[a-z0-9_-]+\.svg$", text):
        return text
    raise ValueError("Некорректный формат аватарки")


def _sanitize_instance_folder(raw: str) -> str:
    text = "".join(" " if (ord(ch) < 32 or ch in '<>:"/\\|?*') else ch for ch in str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text in (".", ".."):
        return ""
    text = text[:_INSTANCE_FOLDER_MAX].rstrip(" .")
    if not text or text in (".", ".."):
        return ""
    if text.upper() in _WINDOWS_RESERVED:
        text = ("_" + text)[:_INSTANCE_FOLDER_MAX].rstrip(" .")
    return text


def _instance_folder_base(record: dict[str, Any]) -> str:
    base = _sanitize_instance_folder(record.get("name") or "")
    if base:
        return base
    version = _sanitize_instance_folder(record.get("mc_version") or "") or "minecraft"
    loader = str(record.get("loader") or "vanilla").strip().lower()
    fallback = f"{version}-{loader}" if loader and loader != "vanilla" else version
    return _sanitize_instance_folder(fallback) or "instance"

DEFAULT_SETTINGS: dict[str, Any] = {
    "active_instance": "",
    "nickname": "Steve",
    "default_memory_mb": 2048,
    "java_path": "",
    "auto_download_java": True,
    "minimize_on_launch": False,
    "notifications_enabled": True,
    "auth_mode": "offline",
    "ms_client_id": "",
    "theme": "cream",
    "instances_view": "cards",
    "cf_api_key": "",
    "cf_proxy_url": "https://api.curse.tools/v1/cf",
    "update_url": "https://oli4ka-dcp.github.io/mini-launcher/updates/latest.json",
}


def default_data_dir() -> Path:
    env = os.environ.get("MINI_LAUNCHER_DATA", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / APP_DIR_NAME


def validate_nickname(name: str) -> str:
    name = (name or "").strip()
    if not (3 <= len(name) <= 16):
        raise ValueError("Никнейм должен быть от 3 до 16 символов")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    if any(ch not in allowed for ch in name):
        raise ValueError("Никнейм может содержать только латинские буквы, цифры и _")
    return name


def _new_instance_record(data: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "Новый инстанс").strip()[:48] or "Новый инстанс"
    mc_version = str(data.get("mc_version") or "1.21.1").strip()
    loader = str(data.get("loader") or "vanilla").strip().lower()
    if loader not in LOADERS:
        loader = "vanilla"
    loader_version = str(data.get("loader_version") or "").strip() if loader != "vanilla" else ""
    try:
        memory = int(data.get("memory_mb") or settings.get("default_memory_mb") or 2048)
    except (TypeError, ValueError):
        memory = 2048
    memory = max(512, min(32768, memory))
    accent = str(data.get("accent") or ACCENTS[0])
    if accent not in ACCENTS:
        accent = ACCENTS[0]
    try:
        width = int(data.get("resolution_width") or 1280)
        height = int(data.get("resolution_height") or 720)
    except (TypeError, ValueError):
        width, height = 1280, 720
    width = max(320, min(7680, width))
    height = max(240, min(4320, height))
    ts = now_ts()
    return {
        "id": uuid.uuid4().hex[:10],
        "name": name,
        "mc_version": mc_version,
        "loader": loader,
        "loader_version": loader_version,
        "memory_mb": memory,
        "java_path": str(data.get("java_path") or "").strip(),
        "resolution_enabled": bool(data.get("resolution_enabled", False)),
        "resolution_width": width,
        "resolution_height": height,
        "fullscreen": bool(data.get("fullscreen", False)),
        "jvm_args": str(data.get("jvm_args") or "").strip()[:1000],
        "game_args": str(data.get("game_args") or "").strip()[:1000],
        "server_host": str(data.get("server_host") or "").strip()[:255],
        "server_port": str(data.get("server_port") or "").strip()[:8],
        "profile_nickname": str(data.get("profile_nickname") or "").strip()[:16],
        "accent": accent,
        "avatar": _clean_avatar(data.get("avatar") or ""),
        "installed": False,
        "version_id": "",
        "created_at": ts,
        "updated_at": ts,
        "last_played": 0,
        "play_time_seconds": 0,
        "size_bytes": dir_size_placeholder(),
        "last_exit": None,
    }


def dir_size_placeholder() -> int:
    return 0


class _CrossProcessLock:
    """Reentrant for the current thread, plus a per-instance cross-process lock file."""

    def __init__(self, store: "Store", instance_id: str):
        self._store = store
        self._iid = str(instance_id or "")
        self._rl = None
        self._fl = None

    def __enter__(self):
        with self._store._lock:
            self._rl = self._store._locks.setdefault(self._iid, threading.RLock())
        self._rl.acquire()
        depth = getattr(self._store._file_depth, "d", None)
        if depth is None:
            depth = {}
            self._store._file_depth.d = depth
        cur = int(depth.get(self._iid, 0))
        try:
            if cur == 0:
                tag = hashlib.sha1(self._iid.encode("utf-8")).hexdigest()[:20]
                self._fl = file_lock(self._store.locks_dir / f"instance-{tag}.lock")
                self._fl.__enter__()
            depth[self._iid] = cur + 1
        except Exception:
            self._rl.release()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        depth = getattr(self._store._file_depth, "d", {}) or {}
        cur = max(0, int(depth.get(self._iid, 1)) - 1)
        if cur <= 0:
            depth.pop(self._iid, None)
            if self._fl is not None:
                try:
                    self._fl.__exit__(exc_type, exc, tb)
                finally:
                    self._fl = None
        else:
            depth[self._iid] = cur
        if self._rl is not None:
            self._rl.release()
        return False


class Store:
    def __init__(self, data_dir: str | os.PathLike | None = None):
        self.data_dir = Path(data_dir).resolve() if data_dir else default_data_dir()
        self.instances_dir = self.data_dir / "instances"
        self.cache_dir = self.data_dir / "cache"
        self.runtimes_dir = self.data_dir / "runtimes"
        self.logs_dir = self.data_dir / "logs"
        for d in (self.data_dir, self.instances_dir, self.cache_dir, self.runtimes_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"
        self.locks_dir = self.data_dir / "locks"
        self.locks_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._locks: dict[str, threading.RLock] = {}
        self._file_depth = threading.local()
        self._settings_mtime: int = -1
        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load_settings()
        self._migrate_instance_folders()

    # ------------------------------------------------------------------ settings
    def _settings_lock_path(self) -> Path:
        return self.locks_dir / "settings.lock"

    def _config_mtime(self) -> int:
        try:
            return self.config_path.stat().st_mtime_ns
        except OSError:
            return 0

    def reload_settings_if_changed(self) -> bool:
        """Перечитывает config.json, если его изменило другое окно лаунчера."""
        if self._config_mtime() != self._settings_mtime:
            self.load_settings()
            return True
        return False

    def load_settings(self) -> dict[str, Any]:
        with self._lock:
            raw = load_json(self.config_path, {}) or {}
            merged = dict(DEFAULT_SETTINGS)
            if isinstance(raw, dict):
                for key in DEFAULT_SETTINGS:
                    if key in raw:
                        merged[key] = raw[key]
            try:
                merged["nickname"] = validate_nickname(str(merged.get("nickname") or "Steve"))
            except ValueError:
                merged["nickname"] = "Steve"
            try:
                merged["default_memory_mb"] = max(512, min(32768, int(merged.get("default_memory_mb") or 2048)))
            except (TypeError, ValueError):
                merged["default_memory_mb"] = 2048
            merged["auto_download_java"] = bool(merged.get("auto_download_java", True))
            # Старая настройка keep_launcher_open=False закрывала лаунчер после запуска.
            # Теперь лаунчер не закрывается, а сворачивается и возвращается после выхода из игры.
            if isinstance(raw, dict) and "keep_launcher_open" in raw and not bool(raw.get("keep_launcher_open", True)):
                merged["minimize_on_launch"] = True
            else:
                merged["minimize_on_launch"] = bool(merged.get("minimize_on_launch", False))
            merged["notifications_enabled"] = bool(merged.get("notifications_enabled", True))
            auth_mode = str(merged.get("auth_mode") or "offline").strip().lower()
            merged["auth_mode"] = auth_mode if auth_mode in ("offline", "microsoft") else "offline"
            merged["ms_client_id"] = str(merged.get("ms_client_id") or "").strip()[:120]
            theme = str(merged.get("theme") or "cream").strip().lower()
            merged["theme"] = theme if theme in THEMES else "cream"
            instances_view = str(merged.get("instances_view") or "cards").strip().lower()
            merged["instances_view"] = instances_view if instances_view in ("cards", "compact", "list") else "cards"
            merged["java_path"] = str(merged.get("java_path") or "").strip()
            merged["cf_api_key"] = str(merged.get("cf_api_key") or "").strip()
            merged["active_instance"] = str(merged.get("active_instance") or "").strip()
            merged["cf_proxy_url"] = str(merged.get("cf_proxy_url") or DEFAULT_SETTINGS["cf_proxy_url"]).strip().rstrip("/")
            if not merged["cf_proxy_url"].startswith("http"):
                merged["cf_proxy_url"] = DEFAULT_SETTINGS["cf_proxy_url"]
            merged["update_url"] = str(merged.get("update_url") or "").strip()[:500]
            self.settings = merged
            self._settings_mtime = self._config_mtime()
            return dict(self.settings)

    def save_settings(self, patch: dict[str, Any] | None = None) -> dict[str, Any]:
        with file_lock(self._settings_lock_path()):
            self.load_settings()
            with self._lock:
                current = dict(self.settings)
                patch = patch or {}
                if "nickname" in patch:
                    current["nickname"] = validate_nickname(str(patch["nickname"]))
                if "default_memory_mb" in patch:
                    try:
                        current["default_memory_mb"] = max(512, min(32768, int(patch["default_memory_mb"])))
                    except (TypeError, ValueError):
                        pass
                if "java_path" in patch:
                    current["java_path"] = str(patch.get("java_path") or "").strip()
                if "auto_download_java" in patch:
                    current["auto_download_java"] = bool(patch["auto_download_java"])
                if "minimize_on_launch" in patch:
                    current["minimize_on_launch"] = bool(patch["minimize_on_launch"])
                if "notifications_enabled" in patch:
                    current["notifications_enabled"] = bool(patch["notifications_enabled"])
                if "auth_mode" in patch:
                    mode = str(patch.get("auth_mode") or "offline").strip().lower()
                    if mode in ("offline", "microsoft"):
                        current["auth_mode"] = mode
                if "ms_client_id" in patch:
                    current["ms_client_id"] = str(patch.get("ms_client_id") or "").strip()[:120]
                if "theme" in patch:
                    theme = str(patch.get("theme") or "cream").strip().lower()
                    if theme in THEMES:
                        current["theme"] = theme
                if "instances_view" in patch:
                    view = str(patch.get("instances_view") or "cards").strip().lower()
                    if view in ("cards", "compact", "list"):
                        current["instances_view"] = view
                if "cf_api_key" in patch:
                    current["cf_api_key"] = str(patch.get("cf_api_key") or "").strip()
                if "cf_proxy_url" in patch:
                    url = str(patch.get("cf_proxy_url") or "").strip().rstrip("/")
                    current["cf_proxy_url"] = url if url.startswith("http") else DEFAULT_SETTINGS["cf_proxy_url"]
                if "update_url" in patch:
                    current["update_url"] = str(patch.get("update_url") or "").strip()[:500]
                if "active_instance" in patch:
                    current["active_instance"] = str(patch.get("active_instance") or "").strip()[:64]
                self.settings = current
                save_json(self.config_path, current)
                self._settings_mtime = self._config_mtime()
                return dict(current)


    # ------------------------------------------------------------------ helpers
    def lock_for(self, instance_id: str) -> "_CrossProcessLock":
        return _CrossProcessLock(self, instance_id)

    def instance_dir(self, instance_id: str) -> Path:
        if (
            not instance_id
            or instance_id in (".", "..")
            or any(c in instance_id for c in "/\\\x00")
            or len(instance_id) > 64
        ):
            raise KeyError("Инстанс не найден")
        return self.instances_dir / instance_id

    def _allocate_instance_id(self, record: dict[str, Any], exclude: set[str] | None = None) -> str:
        try:
            existing = {d.name.casefold() for d in self.instances_dir.iterdir()}
        except OSError:
            existing = set()
        if exclude:
            existing -= {x.casefold() for x in exclude}
        base = _instance_folder_base(record)
        candidate = base
        n = 2
        while candidate.casefold() in existing or (self.instances_dir / candidate).exists():
            suffix = f" ({n})"
            trimmed = base[: max(1, _INSTANCE_FOLDER_MAX - len(suffix))].rstrip(" .")
            candidate = f"{trimmed}{suffix}"
            n += 1
        return candidate

    def _migrate_instance_folders(self) -> None:
        """Переименовывает старые папки-хэши в понятные имена инстансов."""
        with self._lock:
            try:
                dirs = [d for d in self.instances_dir.iterdir() if d.is_dir()]
            except OSError:
                return
            existing = {d.name.casefold() for d in dirs}
            changed_active = False
            for d in sorted(dirs, key=lambda x: x.name):
                data = load_json(d / "instance.json", None)
                if not isinstance(data, dict):
                    continue
                old_id = str(data.get("id") or "")
                if old_id != d.name or not re.fullmatch(r"[0-9a-f]{10}", old_id):
                    continue
                new_id = self._allocate_instance_id(data, exclude={old_id.casefold()})
                if not new_id or new_id.casefold() == old_id.casefold():
                    continue
                target = self.instances_dir / new_id
                try:
                    d.rename(target)
                except OSError:
                    continue
                data["id"] = new_id
                try:
                    save_json(target / "instance.json", data)
                except OSError:
                    try:
                        target.rename(d)
                    except OSError:
                        pass
                    continue
                existing.discard(old_id.casefold())
                existing.add(new_id.casefold())
                if self.settings.get("active_instance") == old_id:
                    self.settings["active_instance"] = new_id
                    changed_active = True
                old_log = self.logs_dir / f"game-{old_id}.log"
                new_log = self.logs_dir / f"game-{new_id}.log"
                if old_log.is_file() and not new_log.exists():
                    try:
                        old_log.rename(new_log)
                    except OSError:
                        pass
            if changed_active:
                save_json(self.config_path, self.settings)

    def game_dir(self, instance_id: str) -> Path:
        return self.instance_dir(instance_id) / ".minecraft"

    def ensure_game_dirs(self, instance_id: str) -> Path:
        game = self.game_dir(instance_id)
        for sub in ("mods", "resourcepacks", "shaderpacks", "saves", "logs", "versions"):
            (game / sub).mkdir(parents=True, exist_ok=True)
        return game

    # ------------------------------------------------------------------ instances
    def _instance_path(self, instance_id: str) -> Path:
        return self.instance_dir(instance_id) / "instance.json"

    def list_instances(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        try:
            dirs = list(self.instances_dir.iterdir())
        except OSError:
            return result
        for d in dirs:
            if not d.is_dir():
                continue
            data = load_json(d / "instance.json", None)
            if isinstance(data, dict) and data.get("id"):
                result.append(data)
        result.sort(key=lambda x: (-float(x.get("last_played") or 0), -float(x.get("created_at") or 0)))
        return result

    def get_instance(self, instance_id: str) -> dict[str, Any]:
        path = self._instance_path(instance_id)
        data = load_json(path, None)
        if not isinstance(data, dict):
            raise KeyError("Инстанс не найден")
        data.setdefault("installed", False)
        data.setdefault("version_id", "")
        data.setdefault("loader", "vanilla")
        data.setdefault("loader_version", "")
        data.setdefault("profile_nickname", "")
        data.setdefault("resolution_enabled", False)
        data.setdefault("resolution_width", 1280)
        data.setdefault("resolution_height", 720)
        data.setdefault("fullscreen", False)
        data.setdefault("jvm_args", "")
        data.setdefault("game_args", "")
        data.setdefault("server_host", "")
        data.setdefault("server_port", "")
        data.setdefault("accent", ACCENTS[0])
        data.setdefault("avatar", "")
        data.setdefault("java_path", "")
        data.setdefault("memory_mb", 2048)
        data.setdefault("mc_version", "1.21.1")
        data.setdefault("name", "Инстанс")
        return data

    def save_instance(self, instance: dict[str, Any]) -> dict[str, Any]:
        instance["updated_at"] = now_ts()
        with self.lock_for(instance["id"]):
            with self._lock:
                save_json(self._instance_path(instance["id"]), instance)
        return instance

    def create_instance(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            record = _new_instance_record(data, self.settings)
            record["id"] = self._allocate_instance_id(record)
            (self.instances_dir / record["id"]).mkdir(parents=True, exist_ok=True)
            self.ensure_game_dirs(record["id"])
            save_json(self._instance_path(record["id"]), record)
            return record

    def update_instance(self, instance_id: str, patch: dict[str, Any], rename_folder: bool = True) -> dict[str, Any]:
        with self.lock_for(instance_id):
            inst = self.get_instance(instance_id)
            old_name = inst.get("name")
            changed_game = False
            if "name" in patch:
                name = str(patch["name"] or "").strip()[:48]
                if not name:
                    raise ValueError("Название инстанса не может быть пустым")
                inst["name"] = name
            if "mc_version" in patch:
                v = str(patch["mc_version"] or "").strip()
                if v and v != inst["mc_version"]:
                    inst["mc_version"] = v
                    changed_game = True
            if "loader" in patch:
                loader = str(patch["loader"] or "vanilla").strip().lower()
                if loader not in LOADERS:
                    raise ValueError("Неизвестный загрузчик")
                if loader != inst["loader"]:
                    inst["loader"] = loader
                    if loader == "vanilla":
                        inst["loader_version"] = ""
                    changed_game = True
            if "loader_version" in patch and inst["loader"] != "vanilla":
                lv = str(patch["loader_version"] or "").strip()
                if lv != inst.get("loader_version", ""):
                    inst["loader_version"] = lv
                    changed_game = True
            if "memory_mb" in patch:
                try:
                    inst["memory_mb"] = max(512, min(32768, int(patch["memory_mb"])))
                except (TypeError, ValueError):
                    raise ValueError("Некорректный объём памяти")
            if "java_path" in patch:
                inst["java_path"] = str(patch.get("java_path") or "").strip()
            if "resolution_enabled" in patch:
                inst["resolution_enabled"] = bool(patch["resolution_enabled"])
            if "resolution_width" in patch:
                inst["resolution_width"] = max(320, min(7680, int(patch["resolution_width"] or 1280)))
            if "resolution_height" in patch:
                inst["resolution_height"] = max(240, min(4320, int(patch["resolution_height"] or 720)))
            if "fullscreen" in patch:
                inst["fullscreen"] = bool(patch["fullscreen"])
            if "jvm_args" in patch:
                inst["jvm_args"] = str(patch.get("jvm_args") or "").strip()[:1000]
            if "game_args" in patch:
                inst["game_args"] = str(patch.get("game_args") or "").strip()[:1000]
            if "server_host" in patch:
                inst["server_host"] = str(patch.get("server_host") or "").strip()[:255]
            if "server_port" in patch:
                port = str(patch.get("server_port") or "").strip()[:8]
                if port and not port.isdigit():
                    raise ValueError("Порт сервера должен быть числом")
                inst["server_port"] = port
            if "profile_nickname" in patch:
                nick = str(patch.get("profile_nickname") or "").strip()[:16]
                if nick:
                    nick = validate_nickname(nick)
                inst["profile_nickname"] = nick
            if "accent" in patch and patch["accent"] in ACCENTS:
                inst["accent"] = patch["accent"]
            if "avatar" in patch:
                inst["avatar"] = _clean_avatar(patch.get("avatar") or "")
            if changed_game:
                inst["installed"] = False
                inst["version_id"] = ""
            if rename_folder and "name" in patch and inst.get("name") != old_name:
                new_id = self._allocate_instance_id(inst, exclude={instance_id.casefold()})
                if new_id.casefold() != instance_id.casefold():
                    old_dir = self.instances_dir / instance_id
                    target = self.instances_dir / new_id
                    try:
                        old_dir.rename(target)
                    except OSError:
                        pass
                    else:
                        old_id = instance_id
                        inst["id"] = new_id
                        instance_id = new_id
                        if self.settings.get("active_instance") == old_id:
                            try:
                                self.set_active(new_id)
                            except Exception:
                                self.settings["active_instance"] = new_id
                                save_json(self.config_path, self.settings)
                        old_log = self.logs_dir / f"game-{old_id}.log"
                        new_log = self.logs_dir / f"game-{new_id}.log"
                        if old_log.is_file() and not new_log.exists():
                            try:
                                old_log.rename(new_log)
                            except OSError:
                                pass
            self.ensure_game_dirs(instance_id)
            return self.save_instance(inst)

    def delete_instance(self, instance_id: str) -> None:
        with self.lock_for(instance_id):
            d = self.instance_dir(instance_id)
            if not d.exists():
                raise KeyError("Инстанс не найден")
            shutil.rmtree(d)

    def duplicate_instance(self, instance_id: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        src = self.get_instance(instance_id)
        raw = options if isinstance(options, dict) else {}
        opts = {key: bool(raw.get(key, True)) for key in _DUP_OPTION_KEYS}
        src_name = str(src.get("name") or "Инстанс")
        new_name = str(raw.get("name") or "").strip()[:48] or f"{src_name} (копия)"[:48]
        payload: dict[str, Any] = {
            "name": new_name,
            "mc_version": src.get("mc_version"),
            "loader": src.get("loader"),
            "loader_version": src.get("loader_version"),
        }
        if opts["settings"]:
            for key in (
                "memory_mb", "java_path", "resolution_enabled", "resolution_width", "resolution_height",
                "fullscreen", "jvm_args", "game_args", "server_host", "server_port", "profile_nickname", "accent", "avatar",
            ):
                if key in src:
                    payload[key] = src.get(key)
        new = self.create_instance(payload)
        try:
            copied = self._copy_instance_files(self.game_dir(instance_id), self.game_dir(new["id"]), opts)
        except Exception:
            try:
                self.delete_instance(new["id"])
            except Exception:
                pass
            raise
        if copied:
            try:
                self.update_size(new["id"])
            except Exception:
                pass
        return {"instance": self.get_instance(new["id"]), "copied": copied}

    def _copy_instance_files(self, src_game: Path, dst_game: Path, opts: dict[str, bool]) -> list[str]:
        copied: list[str] = []

        def copy_dir(*names: str) -> bool:
            ok = False
            for name in names:
                source = src_game / name
                if source.exists():
                    shutil.copytree(source, dst_game / name, dirs_exist_ok=True)
                    ok = True
            return ok

        if opts.get("mods") and copy_dir("mods", "coremods"):
            copied.append("mods")
        if opts.get("resourcepacks") and copy_dir("resourcepacks", "texturepacks"):
            copied.append("resourcepacks")
        if opts.get("shaderpacks") and copy_dir("shaderpacks"):
            copied.append("shaderpacks")
        if opts.get("saves") and copy_dir("saves"):
            copied.append("saves")
        if opts.get("config") and copy_dir("config", "defaultconfigs"):
            copied.append("config")
        if opts.get("options") and src_game.is_dir():
            ok = False
            for entry in src_game.iterdir():
                if not entry.is_file():
                    continue
                low = entry.name.lower()
                if low == "mini-content.json" or low.startswith("hs_err_pid") or low.endswith((".log", ".tmp")):
                    continue
                shutil.copy2(entry, dst_game / entry.name)
                ok = True
            if ok:
                copied.append("options")
        if opts.get("extras") and src_game.is_dir():
            ok = False
            for entry in src_game.iterdir():
                if not entry.is_dir():
                    continue
                if entry.name in _COPY_HANDLED_DIRS or entry.name in _COPY_EXCLUDED_DIRS:
                    continue
                shutil.copytree(entry, dst_game / entry.name, dirs_exist_ok=True)
                ok = True
            if ok:
                copied.append("extras")
        allowed_kinds = set()
        if opts.get("mods"):
            allowed_kinds.add("mods")
        if opts.get("resourcepacks"):
            allowed_kinds.add("resourcepacks")
        if opts.get("shaderpacks"):
            allowed_kinds.add("shaderpacks")
        if allowed_kinds and (src_game / "mini-content.json").is_file():
            registry = load_json(src_game / "mini-content.json", None)
            if isinstance(registry, dict) and isinstance(registry.get("items"), dict):
                filtered = {
                    key: value for key, value in registry["items"].items()
                    if isinstance(value, dict) and value.get("kind") in allowed_kinds
                }
                out = {key: value for key, value in registry.items() if key != "items"}
                out["items"] = filtered
                save_json(dst_game / "mini-content.json", out)
        return copied

    def set_active(self, instance_id: str) -> None:
        inst = self.get_instance(instance_id)
        self.save_settings({"active_instance": inst["id"]})

    def ensure_active_instance(self) -> str:
        """Возвращает id активного инстанса; если инстансов нет — пустую строку."""
        instances = self.list_instances()
        ids = {i["id"] for i in instances}
        active = str(self.settings.get("active_instance") or "")
        if active in ids:
            return active
        if instances:
            active = instances[0]["id"]
            self.set_active(active)
            return active
        if active:
            try:
                self.save_settings({"active_instance": ""})
            except Exception:
                pass
        return ""

    def active_instance_id(self) -> str:
        return self.ensure_active_instance()

    # ------------------------------------------------------------------ content registry
    def _registry_path(self, instance_id: str) -> Path:
        return self.ensure_game_dirs(instance_id) / "mini-content.json"

    def load_registry(self, instance_id: str) -> dict[str, Any]:
        raw = load_json(self._registry_path(instance_id), None)
        if not isinstance(raw, dict) or not isinstance(raw.get("items"), dict):
            return {"items": {}}
        return raw

    def save_registry(self, instance_id: str, registry: dict[str, Any]) -> None:
        with self.lock_for(instance_id):
            save_json(self._registry_path(instance_id), registry)

    def registry_key(self, source: str, project_id: str) -> str:
        return f"{source}:{project_id}"

    def update_size(self, instance_id: str) -> int:
        inst = self.get_instance(instance_id)
        size = dir_size(self.instance_dir(instance_id))
        inst["size_bytes"] = size
        self.save_instance(inst)
        return size

    def content_summary(self, instance_id: str) -> dict[str, Any]:
        game = self.game_dir(instance_id)
        counts = {"mods": 0, "resourcepacks": 0, "shaderpacks": 0}
        for kind in counts:
            folder = game / kind
            if not folder.is_dir():
                continue
            try:
                for entry in folder.iterdir():
                    if entry.name.startswith("."):
                        continue
                    low = entry.name.lower()
                    if entry.is_file() and (low.endswith(".jar") or low.endswith(".zip") or ".jar.disabled" in low or ".zip.disabled" in low):
                        counts[kind] += 1
                    elif entry.is_dir() and kind in ("resourcepacks", "shaderpacks"):
                        counts[kind] += 1
            except OSError:
                pass
        registry = self.load_registry(instance_id)
        return {"counts": counts, "registered": len(registry.get("items", {}))}

    def public_instance(self, instance: dict[str, Any], running: bool = False) -> dict[str, Any]:
        iid = instance["id"]
        counts = {"mods": 0, "resourcepacks": 0, "shaderpacks": 0}
        try:
            counts = self.content_summary(iid)["counts"]
        except Exception:
            pass
        out = dict(instance)
        out["counts"] = counts
        out["running"] = running
        out["game_dir"] = str(self.game_dir(iid))
        out["active"] = iid == self.settings.get("active_instance")
        return out
