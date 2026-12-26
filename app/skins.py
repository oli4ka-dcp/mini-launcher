"""Скины Ely.by: публичное превью, настройка CustomSkinLoader и подготовка инстансов."""
from __future__ import annotations

import base64
import copy
import json
import shutil
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .catalog import USER_AGENT
from .store import Store, validate_nickname
from .tasks import TaskManager
from .util import fmt_size, load_json, now_ts, save_json, safe_filename

CSL_PROJECT_ID = "idMHQ4n2"
CSL_PROJECT_TITLE = "CustomSkinLoader"
SUPPORTED_LOADERS = ("fabric", "forge", "neoforge", "quilt")
ELY_SKIN_ROOT = "https://skinsystem.ely.by/textures/"
ELY_SKIN_DIR = "https://skinsystem.ely.by/skins/"
ELY_CAPE_DIR = "https://skinsystem.ely.by/cloaks/"
ELY_SITE = "https://ely.by/"
ELY_LOGIN_URL = "https://ely.by/authorization/login"

DEFAULT_CONFIG: dict[str, Any] = {
    "version": "15.2",
    "buildNumber": 42,
    "loadlist": [
        {"name": "ElyBy", "type": "ElyByAPI", "root": ELY_SKIN_ROOT},
        {"name": "GameProfile", "type": "GameProfile"},
        {
            "name": "Mojang",
            "type": "MojangAPI",
            "apiRoot": "https://api.mojang.com/",
            "sessionRoot": "https://sessionserver.mojang.com/",
        },
    ],
    "enableTransparentSkin": True,
    "forceLoadAllTextures": True,
    "enableCape": True,
    "threadPoolSize": 8,
    "enableLogStdOut": False,
    "cacheExpiry": 30,
    "forceUpdateSkull": False,
    "enableLocalProfileCache": False,
    "enableCacheAutoClean": False,
    "forceDisableCache": False,
}


class SkinService:
    def __init__(self, store: Store, tasks: TaskManager, mc: Any, catalog: Any):
        self.store = store
        self.tasks = tasks
        self.mc = mc
        self.catalog = catalog
        self._lookup_lock = threading.Lock()
        self._lookup_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    # ------------------------------------------------------------------ состояние
    @staticmethod
    def _config_path(game: Path) -> Path:
        return game / "CustomSkinLoader" / "CustomSkinLoader.json"

    @staticmethod
    def _is_ely_entry(entry: Any) -> bool:
        if not isinstance(entry, dict):
            return False
        name = str(entry.get("name") or "").strip().lower()
        etype = str(entry.get("type") or "").strip().lower()
        root = str(entry.get("root") or "").strip().lower()
        return name == "elyby" or (etype == "elybyapi" and "skinsystem.ely.by" in root)

    def _config_state(self, game: Path) -> dict[str, Any]:
        path = self._config_path(game)
        if not path.is_file():
            return {"exists": False, "elyby": False, "priority": False, "cape": False, "ready": False, "path": str(path)}
        raw = load_json(path, None)
        if not isinstance(raw, dict) or not isinstance(raw.get("loadlist"), list):
            return {"exists": True, "elyby": False, "priority": False, "cape": bool(raw.get("enableCape")) if isinstance(raw, dict) else False, "ready": False, "path": str(path)}
        loadlist = raw.get("loadlist") or []
        idx = next((i for i, entry in enumerate(loadlist) if self._is_ely_entry(entry)), -1)
        cape = bool(raw.get("enableCape"))
        return {
            "exists": True,
            "elyby": idx >= 0,
            "priority": idx == 0,
            "cape": cape,
            "ready": idx == 0 and cape,
            "path": str(path),
        }

    @staticmethod
    def _mod_state(game: Path) -> dict[str, Any]:
        folder = game / "mods"
        enabled: Path | None = None
        disabled: Path | None = None
        if folder.is_dir():
            try:
                for p in sorted(folder.iterdir(), key=lambda x: x.name.lower()):
                    if not p.is_file():
                        continue
                    low = p.name.lower()
                    if "customskinloader" not in low:
                        continue
                    if low.endswith(".jar") and enabled is None:
                        enabled = p
                    elif low.endswith(".jar.disabled") and disabled is None:
                        disabled = p
            except OSError:
                pass
        return {
            "has_mod": bool(enabled or disabled),
            "enabled": bool(enabled),
            "filename": enabled.name if enabled else (disabled.name if disabled else ""),
            "enabled_file": enabled,
            "disabled_file": disabled,
        }

    def overview(self) -> dict[str, Any]:
        nickname = str(self.store.settings.get("nickname") or "Steve")
        instances: list[dict[str, Any]] = []
        for raw in self.store.list_instances():
            iid = str(raw.get("id") or "")
            if not iid:
                continue
            inst = self.store.get_instance(iid)
            loader = str(inst.get("loader") or "vanilla").lower()
            game = self.store.game_dir(iid)
            mod_state = self._mod_state(game)
            cfg_state = self._config_state(game)
            override = str(inst.get("profile_nickname") or "").strip()
            effective = override or nickname
            nickname_ok = effective.lower() == nickname.lower()
            compatible = loader in SUPPORTED_LOADERS
            ready = bool(compatible and mod_state["enabled"] and cfg_state["ready"] and nickname_ok)
            needs_setup = bool(compatible and not (mod_state["enabled"] and cfg_state["ready"]))
            instances.append(
                {
                    "id": iid,
                    "name": inst.get("name") or iid,
                    "mc_version": inst.get("mc_version") or "",
                    "loader": loader,
                    "loader_name": loader.capitalize() if loader != "vanilla" else "Vanilla",
                    "compatible": compatible,
                    "nickname": effective,
                    "profile_nickname": override,
                    "nickname_ok": nickname_ok,
                    "mod_state": {
                        "has_mod": mod_state["has_mod"],
                        "enabled": mod_state["enabled"],
                        "filename": mod_state["filename"],
                    },
                    "config_state": cfg_state,
                    "ready": ready,
                    "needs_setup": needs_setup,
                    "running": self.mc.is_running(iid),
                }
            )
        return {
            "nickname": nickname,
            "instances": instances,
            "compatible_count": sum(1 for x in instances if x["compatible"]),
            "ready_count": sum(1 for x in instances if x["ready"]),
            "needs_setup_count": sum(1 for x in instances if x["needs_setup"]),
            "elyby_url": ELY_LOGIN_URL,
        }

    def save_profile(self, nickname: str, sync_instances: bool = False) -> dict[str, Any]:
        nick = validate_nickname(str(nickname or ""))
        settings = self.store.save_settings({"nickname": nick})
        changed: list[str] = []
        if sync_instances:
            for raw in self.store.list_instances():
                iid = str(raw.get("id") or "")
                if not iid:
                    continue
                inst = self.store.get_instance(iid)
                if str(inst.get("profile_nickname") or "").strip():
                    self.store.update_instance(iid, {"profile_nickname": ""})
                    changed.append(iid)
        return {"settings": settings, "overview": self.overview(), "synced_instances": changed}

    # ------------------------------------------------------------------ превью Ely.by
    def lookup(self, nickname: str) -> dict[str, Any]:
        nick = validate_nickname(str(nickname or ""))
        key = nick.lower()
        now = time.time()
        with self._lookup_lock:
            cached = self._lookup_cache.get(key)
            if cached and now - cached[0] < 120:
                return dict(cached[1])
        result = self._lookup_remote(nick)
        with self._lookup_lock:
            self._lookup_cache[key] = (now, result)
        return dict(result)

    @staticmethod
    def _png_bytes(resp: requests.Response) -> bytes | None:
        if resp.status_code != 200:
            return None
        content = resp.content or b""
        if len(content) > 5 * 1024 * 1024:
            return None
        ctype = (resp.headers.get("content-type") or "").lower()
        if "png" not in ctype and not content.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        return content

    def _lookup_remote(self, nick: str) -> dict[str, Any]:
        headers = {"User-Agent": USER_AGENT}
        quoted = quote(nick, safe="")
        direct_exc: Exception | None = None
        direct_status: int | None = None
        skin_bytes: bytes | None = None
        meta: dict[str, Any] = {}
        meta_status: int | None = None
        meta_exc: Exception | None = None

        def fetch(url: str) -> requests.Response:
            return requests.get(url, headers=headers, timeout=(4, 10), allow_redirects=True)

        # Сначала быстрый публичный PNG скина.
        try:
            r = fetch(f"{ELY_SKIN_DIR}{quoted}.png")
            direct_status = r.status_code
            skin_bytes = self._png_bytes(r)
        except requests.RequestException as exc:
            direct_exc = exc

        # Если прямой URL не дал PNG, смотрим JSON /textures и пробуем указанный в нём URL.
        if skin_bytes is None:
            try:
                rmeta = fetch(f"{ELY_SKIN_ROOT}{quoted}")
                meta_status = rmeta.status_code
                if rmeta.status_code == 200:
                    try:
                        parsed = rmeta.json()
                        if isinstance(parsed, dict):
                            meta = parsed
                    except ValueError:
                        meta = {}
                    skin_url = str(((meta.get("SKIN") or {}).get("url")) or "")
                    if skin_url and skin_bytes is None:
                        try:
                            fallback = fetch(skin_url)
                            skin_bytes = self._png_bytes(fallback)
                        except requests.RequestException:
                            pass
            except requests.RequestException as exc:
                meta_exc = exc

        if skin_bytes is None:
            hard_error = direct_exc is not None or meta_exc is not None
            if direct_status is not None and direct_status >= 500 and not (meta_status in (200, 204, 404)):
                hard_error = True
            if direct_status in (200, 204, 404) and skin_bytes is None and meta_exc is None and meta_status not in (500, 502, 503, 504):
                hard_error = False
            if hard_error:
                err = direct_exc or meta_exc
                detail = f": {err}" if err else ""
                return {
                    "nickname": nick,
                    "found": False,
                    "status": "unavailable",
                    "model": "classic",
                    "skin_data_url": "",
                    "cape_data_url": "",
                    "has_cape": False,
                    "message": f"Не удалось связаться с Ely.by{detail}. Проверьте подключение к интернету.",
                    "profile_url": ELY_SITE,
                    "checked_at": now_ts(),
                }
            return {
                "nickname": nick,
                "found": False,
                "status": "not_found",
                "model": "classic",
                "skin_data_url": "",
                "cape_data_url": "",
                "has_cape": False,
                "message": "Скин с таким ником не найден на Ely.by. Загрузите скин в аккаунт Ely.by с этим ником или проверьте написание.",
                "profile_url": ELY_SITE,
                "checked_at": now_ts(),
            }

        # Модель скина и запасной URL плаща.
        if not meta:
            try:
                rmeta = fetch(f"{ELY_SKIN_ROOT}{quoted}")
                meta_status = rmeta.status_code
                if rmeta.status_code == 200:
                    try:
                        parsed = rmeta.json()
                        if isinstance(parsed, dict):
                            meta = parsed
                    except ValueError:
                        pass
            except requests.RequestException:
                pass
        skin_info = meta.get("SKIN") if isinstance(meta, dict) else {}
        model = "classic"
        if isinstance(skin_info, dict):
            metadata = skin_info.get("metadata")
            if isinstance(metadata, dict) and str(metadata.get("model") or "").lower() == "slim":
                model = "slim"

        cape_bytes: bytes | None = None
        cape_exc: Exception | None = None
        try:
            rc = fetch(f"{ELY_CAPE_DIR}{quoted}.png")
            cape_bytes = self._png_bytes(rc)
        except requests.RequestException as exc:
            cape_exc = exc
        if cape_bytes is None and isinstance(meta, dict):
            cape_url = str(((meta.get("CAPE") or {}).get("url")) or "")
            if cape_url:
                try:
                    cape_bytes = self._png_bytes(fetch(cape_url))
                except requests.RequestException as exc:
                    cape_exc = exc
        skin_data = "data:image/png;base64," + base64.b64encode(skin_bytes).decode("ascii")
        cape_data = ("data:image/png;base64," + base64.b64encode(cape_bytes).decode("ascii")) if cape_bytes else ""
        return {
            "nickname": nick,
            "found": True,
            "status": "found",
            "model": model,
            "skin_data_url": skin_data,
            "cape_data_url": cape_data,
            "has_cape": bool(cape_data),
            "message": "Скин найден на Ely.by." + ("" if cape_data else " Плащ на аккаунте не указан."),
            "profile_url": ELY_SITE,
            "checked_at": now_ts(),
        }

    # ------------------------------------------------------------------ CustomSkinLoader
    def _ensure_config(self, instance_id: str) -> bool:
        game = self.store.ensure_game_dirs(instance_id)
        path = self._config_path(game)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, Any] | None = None
        if path.is_file():
            raw = load_json(path, None)
            if isinstance(raw, dict):
                existing = raw
            else:
                backup = path.with_name(path.name + ".broken")
                if not backup.exists():
                    try:
                        shutil.copy2(path, backup)
                    except OSError:
                        pass
        cfg: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        if existing is not None:
            for k, v in existing.items():
                cfg[k] = v if k != "loadlist" else v
        loadlist = cfg.get("loadlist")
        if not isinstance(loadlist, list):
            loadlist = copy.deepcopy(DEFAULT_CONFIG["loadlist"])
        else:
            loadlist = [dict(x) for x in loadlist if isinstance(x, dict)]
        ely_idx = next((i for i, entry in enumerate(loadlist) if self._is_ely_entry(entry)), -1)
        if ely_idx >= 0:
            ely_entry = loadlist.pop(ely_idx)
            ely_entry.update({"name": "ElyBy", "type": "ElyByAPI", "root": ELY_SKIN_ROOT})
        else:
            ely_entry = {"name": "ElyBy", "type": "ElyByAPI", "root": ELY_SKIN_ROOT}
        loadlist.insert(0, ely_entry)
        cfg["loadlist"] = loadlist
        cfg["enableCape"] = True
        cfg.setdefault("version", "15.2")
        cfg.setdefault("buildNumber", 42)
        cfg.setdefault("enableTransparentSkin", True)
        cfg.setdefault("forceLoadAllTextures", True)
        cfg.setdefault("threadPoolSize", 8)
        cfg.setdefault("enableLogStdOut", False)
        cfg.setdefault("cacheExpiry", 30)
        cfg.setdefault("forceUpdateSkull", False)
        cfg.setdefault("enableLocalProfileCache", False)
        cfg.setdefault("enableCacheAutoClean", False)
        cfg.setdefault("forceDisableCache", False)
        if existing == cfg and path.is_file():
            return False
        save_json(path, cfg)
        return True

    def setup_task(self, instance_ids: list[str] | None = None) -> dict[str, Any]:
        if instance_ids:
            ids: list[str] = []
            for raw in instance_ids:
                iid = str(raw or "").strip()
                if iid and iid not in ids:
                    self.store.get_instance(iid)
                    ids.append(iid)
        else:
            ids = [x["id"] for x in self.overview()["instances"] if x["needs_setup"]]
        return self.mc.submit("skins", "Подготовка скинов", lambda tid: self._setup(tid, ids))

    def _setup(self, tid: str, ids: list[str]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        total = max(1, len(ids))
        for idx, iid in enumerate(ids):
            self.tasks.check_cancelled(tid)
            inst = self.store.get_instance(iid)
            name = inst.get("name") or iid
            loader = str(inst.get("loader") or "vanilla").lower()
            self.tasks.update(tid, progress=idx / total, message=f"Подготовка скинов: {name}")
            if loader not in SUPPORTED_LOADERS:
                results.append(
                    {
                        "instance_id": iid,
                        "name": name,
                        "ok": False,
                        "skipped": True,
                        "message": "Не подходит: нужен Fabric, Quilt, Forge или NeoForge.",
                    }
                )
                continue
            try:
                with self.mc._busy_instance(iid):
                    with self.store.lock_for(iid):
                        game = self.store.ensure_game_dirs(iid)
                        mod_state = self._mod_state(game)
                        enabled_disabled = False
                        if not mod_state["enabled"] and mod_state["disabled_file"] is not None:
                            try:
                                target = game / "mods" / safe_filename(mod_state["disabled_file"].name[:-9])
                                mod_state["disabled_file"].rename(target)
                                enabled_disabled = True
                            except OSError:
                                pass
                        mod_state = self._mod_state(game)
                        installed_now = False
                        install_warnings: list[str] = []
                        if not mod_state["enabled"]:
                            meta = self.mc._light_meta("modrinth", CSL_PROJECT_ID, "mod")
                            installed: list[dict[str, Any]] = []
                            warnings: list[str] = []
                            optional: list[dict[str, Any]] = []
                            visited: set[str] = set()
                            self.mc._install_mr_recursive(
                                tid,
                                iid,
                                inst,
                                CSL_PROJECT_ID,
                                "mod",
                                None,
                                visited,
                                installed,
                                warnings,
                                optional,
                                False,
                                meta,
                            )
                            installed_now = any(str(x.get("project_id") or "") == CSL_PROJECT_ID for x in installed)
                            install_warnings = warnings
                        config_written = self._ensure_config(iid)
                        state = self._mod_state(game)
                        cfg_ok = self._config_state(game)["ready"]
                        ok = bool(state["enabled"] and cfg_ok)
                        self.store.update_size(iid)
                        msg = "Готово" if ok else "Файл мода или конфиг не найден после установки"
                        if enabled_disabled:
                            msg = "Мод включён, конфигурация обновлена" if ok else msg
                        elif installed_now:
                            msg = "CustomSkinLoader установлен и настроен" if ok else msg
                        elif config_written:
                            msg = "Конфигурация Ely.by обновлена" if ok else msg
                        results.append(
                            {
                                "instance_id": iid,
                                "name": name,
                                "ok": ok,
                                "skipped": False,
                                "installed": installed_now,
                                "config_written": config_written,
                                "enabled_mod": enabled_disabled,
                                "message": msg,
                                "warnings": install_warnings,
                            }
                        )
            except Exception as exc:  # noqa: BLE001
                results.append(
                    {
                        "instance_id": iid,
                        "name": name,
                        "ok": False,
                        "skipped": False,
                        "error": str(exc)[:500],
                        "message": f"Ошибка: {str(exc)[:300]}",
                    }
                )
        self.tasks.update(tid, progress=0.98, message="Подготовка скинов завершена")
        return {
            "instance_ids": ids,
            "results": results,
            "ok_count": sum(1 for x in results if x.get("ok")),
            "failed_count": sum(1 for x in results if not x.get("ok") and not x.get("skipped")),
            "skipped_count": sum(1 for x in results if x.get("skipped")),
        }
