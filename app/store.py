"""Хранилище настроек, инстансов и установленного контента."""
from __future__ import annotations

import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .util import dir_size, load_json, now_ts, save_json

APP_DIR_NAME = "MiniLauncher"
LOADERS = ("vanilla", "fabric", "forge", "neoforge", "quilt")
ACCENTS = ["#9be564", "#6ee7d8", "#8fb8ff", "#f6b45c", "#f58ea8", "#c39bff"]
THEMES = ("cream", "graphite", "night", "forest", "sunset", "neon")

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
        self._lock = threading.RLock()
        self._locks: dict[str, threading.RLock] = {}
        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load_settings()

    # ------------------------------------------------------------------ settings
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
            merged["java_path"] = str(merged.get("java_path") or "").strip()
            merged["cf_api_key"] = str(merged.get("cf_api_key") or "").strip()
            merged["active_instance"] = str(merged.get("active_instance") or "").strip()
            merged["cf_proxy_url"] = str(merged.get("cf_proxy_url") or DEFAULT_SETTINGS["cf_proxy_url"]).strip().rstrip("/")
            if not merged["cf_proxy_url"].startswith("http"):
                merged["cf_proxy_url"] = DEFAULT_SETTINGS["cf_proxy_url"]
            merged["update_url"] = str(merged.get("update_url") or "").strip()[:500]
            self.settings = merged
            return dict(self.settings)

    def save_settings(self, patch: dict[str, Any] | None = None) -> dict[str, Any]:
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
            if "cf_api_key" in patch:
                current["cf_api_key"] = str(patch.get("cf_api_key") or "").strip()
            if "cf_proxy_url" in patch:
                url = str(patch.get("cf_proxy_url") or "").strip().rstrip("/")
                current["cf_proxy_url"] = url if url.startswith("http") else DEFAULT_SETTINGS["cf_proxy_url"]
            if "update_url" in patch:
                current["update_url"] = str(patch.get("update_url") or "").strip()[:500]
            self.settings = current
            save_json(self.config_path, current)
            return dict(current)

    # ------------------------------------------------------------------ helpers
    def lock_for(self, instance_id: str) -> threading.RLock:
        with self._lock:
            if instance_id not in self._locks:
                self._locks[instance_id] = threading.RLock()
            return self._locks[instance_id]

    def instance_dir(self, instance_id: str) -> Path:
        if not instance_id or any(c in instance_id for c in "/\\..") or len(instance_id) > 40:
            raise KeyError("Инстанс не найден")
        return self.instances_dir / instance_id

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
        data.setdefault("java_path", "")
        data.setdefault("memory_mb", 2048)
        data.setdefault("mc_version", "1.21.1")
        data.setdefault("name", "Инстанс")
        return data

    def save_instance(self, instance: dict[str, Any]) -> dict[str, Any]:
        instance["updated_at"] = now_ts()
        with self._lock:
            save_json(self._instance_path(instance["id"]), instance)
        return instance

    def create_instance(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            record = _new_instance_record(data, self.settings)
            while (self.instances_dir / record["id"]).exists():
                record["id"] = uuid.uuid4().hex[:10]
            (self.instances_dir / record["id"]).mkdir(parents=True, exist_ok=True)
            self.ensure_game_dirs(record["id"])
            save_json(self._instance_path(record["id"]), record)
            if not self.settings.get("active_instance") and not load_json(self.config_path, {}).get("active_instance"):
                pass
            return record

    def update_instance(self, instance_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock_for(instance_id):
            inst = self.get_instance(instance_id)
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
            if changed_game:
                inst["installed"] = False
                inst["version_id"] = ""
            self.ensure_game_dirs(instance_id)
            return self.save_instance(inst)

    def delete_instance(self, instance_id: str) -> None:
        with self.lock_for(instance_id):
            d = self.instance_dir(instance_id)
            if not d.exists():
                raise KeyError("Инстанс не найден")
            shutil.rmtree(d)

    def set_active(self, instance_id: str) -> None:
        inst = self.get_instance(instance_id)
        with self._lock:
            self.settings["active_instance"] = inst["id"]
            save_json(self.config_path, self.settings)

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
            self.settings["active_instance"] = ""
            with self._lock:
                save_json(self.config_path, self.settings)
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
