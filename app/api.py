"""Публичный API для интерфейса (pywebview.js_api)."""
from __future__ import annotations

import ctypes
import functools
import os
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .catalog import Catalog
from .java_env import detect_java, probe_java, system_info
from .microsoft_auth import MicrosoftAuth
from .minecraft_service import MinecraftService, _friendly_error
from .servers import ServerService
from .skins import SkinService
from .store import ACCENTS, Store
from .support_service import SupportService
from .updater import Updater
from .tasks import TaskManager


def _err_text(exc: BaseException) -> str:
    if isinstance(exc, KeyError):
        return str(exc.args[0]) if exc.args else "Не найдено"
    return _friendly_error(exc)


def guard(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            store = getattr(self, "_store", None)
            if store is not None:
                store.reload_settings_if_changed()
            return fn(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _err_text(exc)}

    return wrapper


class Api:
    def __init__(self, window=None):
        self._store = Store()
        self._tasks = TaskManager()
        self._catalog = Catalog(self._store)
        self._auth = MicrosoftAuth(self._store)
        self._mc = MinecraftService(self._store, self._tasks, self._catalog, auth=self._auth)
        self._skins = SkinService(self._store, self._tasks, self._mc, self._catalog)
        self._servers = ServerService(self._store, self._tasks, self._mc)
        self._support = SupportService(self._store)
        self._updater = Updater(self._store, self._tasks)
        self._window = window

    def attach_window(self, window) -> None:
        self._window = window

    # ------------------------------------------------------------------ bootstrap / state
    @guard
    def get_bootstrap(self) -> dict[str, Any]:
        active = self._store.ensure_active_instance()
        instances = [self._store.public_instance(i, self._mc.is_running(i["id"])) for i in self._store.list_instances()]
        extra = [p for p in (self._store.settings.get("java_path"),) if p]
        javas = detect_java(self._store.runtimes_dir, extra_paths=extra)
        info = system_info()
        return {
            "ok": True,
            "app": {
                "name": "Мини-Лаунчер",
                "version": __version__,
                "data_dir": str(self._store.data_dir),
                "exe_path": sys.executable if getattr(sys, "frozen", False) else "",
                "exe_size_mb": round(os.path.getsize(sys.executable) / 1048576, 1) if getattr(sys, "frozen", False) and os.path.exists(sys.executable) else 0,
                "frozen": bool(getattr(sys, "frozen", False)),
                "python": sys.version.split()[0],
            },
            "settings": dict(self._store.settings),
            "auth": self._auth.get_state(),
            "instances": instances,
            "active_instance_id": active,
            "javas": javas,
            "system": info,
            "running": self._mc.running_map(),
            "tasks": self._tasks.active(),
            "accents": ACCENTS,
            "catalog": {
                "using_proxy": not bool((self._store.settings.get("cf_api_key") or "").strip()),
                "proxy_url": self._store.settings.get("cf_proxy_url") or "",
            },
        }

    @guard
    def get_state(self) -> dict[str, Any]:
        active = self._store.ensure_active_instance()
        instances = [self._store.public_instance(i, self._mc.is_running(i["id"])) for i in self._store.list_instances()]
        return {
            "ok": True,
            "instances": instances,
            "active_instance_id": active,
            "running": self._mc.running_map(),
            "tasks": self._tasks.active(),
            "settings": dict(self._store.settings),
            "auth": self._auth.get_state(),
        }

    @guard
    def get_instance(self, instance_id: str) -> dict[str, Any]:
        inst = self._store.get_instance(instance_id)
        return {"ok": True, "instance": self._store.public_instance(inst, self._mc.is_running(instance_id))}

    # ------------------------------------------------------------------ instances
    @guard
    def create_instance(self, payload: dict[str, Any]) -> dict[str, Any]:
        inst = self._store.create_instance(payload or {})
        active = self._store.active_instance_id()
        if not active:
            self._store.set_active(inst["id"])
        return {
            "ok": True,
            "instance": self._store.public_instance(inst, False),
            "instances": [self._store.public_instance(i, self._mc.is_running(i["id"])) for i in self._store.list_instances()],
            "active_instance_id": self._store.active_instance_id(),
        }

    @guard
    def update_instance(self, instance_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        old_id = instance_id
        running = self._mc.is_running(instance_id)
        if running and isinstance(patch, dict) and "name" in patch:
            current = self._store.get_instance(instance_id)
            new_name = str(patch.get("name") or "").strip()
            if new_name and new_name != str(current.get("name") or ""):
                raise RuntimeError("Нельзя переименовать инстанс, пока Minecraft запущен")
        can_rename = not (running or self._mc.is_busy(instance_id))
        inst = self._store.update_instance(instance_id, patch or {}, rename_folder=can_rename)
        return {
            "ok": True,
            "instance": self._store.public_instance(inst, self._mc.is_running(inst["id"])),
            "old_id": old_id,
            "active_instance_id": self._store.active_instance_id(),
        }

    @guard
    def delete_instance(self, instance_id: str) -> dict[str, Any]:
        if self._mc.is_running(instance_id):
            raise RuntimeError("Сначала остановите игру в этом инстансе")
        if self._mc.is_busy(instance_id):
            raise RuntimeError("Дождитесь завершения установки или другой операции с инстансом")
        self._store.delete_instance(instance_id)
        active = self._store.ensure_active_instance()
        return {"ok": True, "active_instance_id": active, "instances": [self._store.public_instance(i, self._mc.is_running(i["id"])) for i in self._store.list_instances()]}

    @guard
    def set_active_instance(self, instance_id: str) -> dict[str, Any]:
        self._store.set_active(instance_id)
        return {"ok": True, "active_instance_id": instance_id}

    @guard
    def duplicate_instance(self, instance_id: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self._store.duplicate_instance(instance_id, options or {})
        return {
            "ok": True,
            "instance": self._store.public_instance(result["instance"], False),
            "copied": result.get("copied", []),
        }

    # ------------------------------------------------------------------ versions
    @guard
    def get_minecraft_versions(self) -> dict[str, Any]:
        data = self._catalog.minecraft_versions()
        return {"ok": True, **data}

    @guard
    def get_loader_versions(self, loader: str, mc_version: str) -> dict[str, Any]:
        data = self._catalog.loader_versions(loader, mc_version)
        return {"ok": True, **data}

    # ------------------------------------------------------------------ catalog
    @guard
    def catalog_search(self, instance_id: str, source: str, query: str, project_type: str, sort: str, offset: int = 0, category: str = "") -> dict[str, Any]:
        inst = self._store.get_instance(instance_id)
        data = self._catalog.search(source, query, project_type, inst.get("mc_version") or "", inst.get("loader") or "vanilla", sort, int(offset or 0), 20, category or "")
        return {"ok": True, **data}

    @guard
    def search_modpacks(self, query: str = "", offset: int = 0, limit: int = 20) -> dict[str, Any]:
        data = self._catalog.search_modrinth(str(query or ""), "modpack", "", "", "downloads", int(offset or 0), int(limit or 20))
        return {"ok": True, **data}

    @guard
    def modpack_detail(self, project_id: str) -> dict[str, Any]:
        detail = self._catalog.modpack_detail(str(project_id or ""))
        return {"ok": True, "detail": detail}

    @guard
    def modpack_contents(self, project_id: str, version_id: str = "") -> dict[str, Any]:
        data = self._catalog.modpack_contents(str(project_id or ""), str(version_id or ""))
        return {"ok": True, **data}

    @guard
    def catalog_categories(self, source: str, project_type: str) -> dict[str, Any]:
        return {"ok": True, **self._catalog.categories(source, project_type)}

    @guard
    def catalog_detail(self, instance_id: str, source: str, project_id: str) -> dict[str, Any]:
        inst = self._store.get_instance(instance_id)
        detail = self._catalog.detail(source, str(project_id), inst)
        return {"ok": True, "detail": detail}

    @guard
    def start_project_install(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._store.get_instance(str((payload or {}).get("instance_id") or ""))
        task = self._mc.install_project_task(payload or {})
        return {"ok": True, "task": task}

    @guard
    def start_modpack_install(self, project_id: str, version_id: str = "") -> dict[str, Any]:
        project_id = str(project_id or "").strip()
        if not project_id:
            raise ValueError("Не выбран проект сборки")
        task = self._mc.install_modpack_task(project_id, str(version_id or ""))
        return {"ok": True, "task": task}

    # ------------------------------------------------------------------ tasks / launch
    @guard
    def start_install(self, instance_id: str) -> dict[str, Any]:
        self._store.get_instance(instance_id)
        task = self._mc.install_instance_task(instance_id)
        return {"ok": True, "task": task}

    @guard
    def start_launch(self, instance_id: str) -> dict[str, Any]:
        self._store.get_instance(instance_id)
        if self._mc.is_running(instance_id):
            raise RuntimeError("Minecraft в этом инстансе уже запущен")
        task = self._mc.launch_instance_task(instance_id)
        return {"ok": True, "task": task}

    @guard
    def get_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if not task:
            return {"ok": False, "error": "Задача не найдена"}
        return {"ok": True, "task": task}

    @guard
    def cancel_task(self, task_id: str) -> dict[str, Any]:
        return {"ok": True, "cancelled": self._tasks.request_cancel(task_id)}

    @guard
    def stop_instance(self, instance_id: str) -> dict[str, Any]:
        return self._mc.stop_instance(instance_id)

    @guard
    def minimize_window(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.minimize()
        return {"ok": True}

    @guard
    def restore_window(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.restore()
        return {"ok": True}

    def _window_hwnd(self) -> int:
        try:
            native = getattr(self._window, "native", None)
            if native is not None and hasattr(native, "Handle"):
                return int(native.Handle.ToInt32())
        except Exception:
            pass
        try:
            return int(ctypes.windll.user32.FindWindowW(None, "Мини-Лаунчер"))
        except Exception:
            return 0

    @guard
    def window_state(self) -> dict[str, Any]:
        hwnd = self._window_hwnd()
        maximized = bool(hwnd and ctypes.windll.user32.IsZoomed(hwnd))
        return {"ok": True, "maximized": maximized}

    @guard
    def toggle_maximize(self) -> dict[str, Any]:
        hwnd = self._window_hwnd()
        was_max = bool(hwnd and ctypes.windll.user32.IsZoomed(hwnd))
        if self._window is not None:
            if was_max:
                self._window.restore()
            else:
                self._window.maximize()
        return {"ok": True, "maximized": not was_max}

    @guard
    def close_window(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.destroy()
        return {"ok": True}

    @guard
    def open_url(self, url: str) -> dict[str, Any]:
        parsed = urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Можно открывать только http/https-ссылки")
        webbrowser.open(parsed.geturl(), new=2)
        return {"ok": True}

    # ------------------------------------------------------------------ updates
    @guard
    def check_app_update(self, force: bool = False) -> dict[str, Any]:
        return {"ok": True, **self._updater.check(bool(force))}

    @guard
    def start_app_update(self) -> dict[str, Any]:
        task = self._updater.start_update_task()
        return {"ok": True, "task": task}

    @guard
    def apply_app_update(self) -> dict[str, Any]:
        result = self._updater.apply_update()
        window = self._window
        if window is not None:
            threading.Timer(0.8, lambda: self._destroy_window_quietly(window)).start()
        return result

    @staticmethod
    def _destroy_window_quietly(window: Any) -> None:
        try:
            window.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------ content
    @guard
    def get_content(self, instance_id: str) -> dict[str, Any]:
        data = self._mc.get_content(instance_id)
        return {"ok": True, **data}

    @guard
    def recognize_content(self, instance_id: str, force: bool = False) -> dict[str, Any]:
        data = self._mc.recognize_content(instance_id, bool(force))
        return {"ok": True, **data}

    @guard
    def start_check_updates(self, instance_id: str) -> dict[str, Any]:
        self._store.get_instance(instance_id)
        task = self._mc.check_updates_task(instance_id)
        return {"ok": True, "task": task}

    @guard
    def start_apply_updates(self, payload: dict[str, Any]) -> dict[str, Any]:
        instance_id = str((payload or {}).get("instance_id") or "")
        self._store.get_instance(instance_id)
        task = self._mc.apply_updates_task(payload or {})
        return {"ok": True, "task": task}

    @guard
    def set_content_enabled(self, instance_id: str, kind: str, filename: str, enabled: bool) -> dict[str, Any]:
        data = self._mc.set_content_enabled(instance_id, kind, filename, bool(enabled))
        return {"ok": True, **data}

    @guard
    def delete_content(self, instance_id: str, kind: str, filename: str) -> dict[str, Any]:
        data = self._mc.delete_content(instance_id, kind, filename)
        return {"ok": True, **data}

    @guard
    def uninstall_project(self, instance_id: str, source: str, project_id: str) -> dict[str, Any]:
        data = self._mc.uninstall_project(instance_id, source, str(project_id))
        return {"ok": True, **data}

    # ------------------------------------------------------------------ folders / logs
    @guard
    def open_folder(self, instance_id: str, subpath: str = "") -> dict[str, Any]:
        return self._mc.open_folder(instance_id, subpath or "")

    @guard
    def open_data_folder(self) -> dict[str, Any]:
        self._store.data_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self._store.data_dir))  # noqa: S606
        return {"ok": True, "path": str(self._store.data_dir)}

    @guard
    def close_folders(self, instance_id: str) -> dict[str, Any]:
        self._store.get_instance(instance_id)
        return self._mc.close_folders(instance_id)

    @guard
    def get_game_log(self, instance_id: str, tail: int = 200) -> dict[str, Any]:
        return self._mc.get_game_log(instance_id, int(tail or 200))

    # ------------------------------------------------------------------ skins
    @guard
    def get_skins_state(self) -> dict[str, Any]:
        return {"ok": True, **self._skins.overview()}

    @guard
    def lookup_skin(self, nickname: str) -> dict[str, Any]:
        return {"ok": True, **self._skins.lookup(nickname)}

    @guard
    def save_skin_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        payload = payload or {}
        data = self._skins.save_profile(str(payload.get("nickname") or ""), bool(payload.get("sync_instances")))
        return {"ok": True, **data}

    @guard
    def start_skins_setup(self, payload: dict[str, Any]) -> dict[str, Any]:
        payload = payload or {}
        ids = payload.get("instance_ids")
        if ids is not None and not isinstance(ids, list):
            raise ValueError("Некорректный список инстансов")
        task = self._skins.setup_task([str(x) for x in ids] if ids is not None else None)
        return {"ok": True, "task": task}

    # ------------------------------------------------------------------ servers
    @guard
    def get_servers_state(self, server_id: str = "") -> dict[str, Any]:
        if server_id:
            return {"ok": True, "server": self._servers.overview(server_id)}
        return {"ok": True, "servers": self._servers.list_servers()}

    @guard
    def create_server(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "server": self._servers.create_server(payload or {}), "servers": self._servers.list_servers()}

    @guard
    def update_server(self, server_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "server": self._servers.update_server(server_id, patch or {})}

    @guard
    def save_server_settings(self, server_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "server": self._servers.update_server(server_id, payload or {})}

    @guard
    def delete_server(self, server_id: str) -> dict[str, Any]:
        self._servers.delete_server(server_id)
        return {"ok": True, "servers": self._servers.list_servers()}

    @guard
    def prepare_server(self, server_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        task = self._servers.prepare_task(server_id, payload or {})
        return {"ok": True, "task": task}

    @guard
    def start_server_prepare(self, server_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        task = self._servers.prepare_task(server_id, payload or {})
        return {"ok": True, "task": task}

    @guard
    def start_server(self, server_id: str) -> dict[str, Any]:
        task = self._servers.start_task(server_id)
        return {"ok": True, "task": task}

    @guard
    def stop_server(self, server_id: str) -> dict[str, Any]:
        return self._servers.stop_server(server_id)

    @guard
    def get_server_log(self, server_id: str, tail: int = 200) -> dict[str, Any]:
        return self._servers.get_log(server_id, int(tail or 200))

    @guard
    def open_server_folder(self, server_id: str) -> dict[str, Any]:
        return self._servers.open_folder(server_id)

    @guard
    def list_server_content(self, server_id: str) -> dict[str, Any]:
        return {"ok": True, **self._servers.list_content(server_id)}

    @guard
    def search_server_content(self, server_id: str, kind: str, query: str, offset: int = 0) -> dict[str, Any]:
        return {"ok": True, **self._servers.search_content(server_id, kind, query, int(offset or 0))}

    @guard
    def server_content_detail(self, server_id: str, project_id: str, kind: str) -> dict[str, Any]:
        return {"ok": True, "detail": self._servers.content_detail(server_id, project_id, kind)}

    @guard
    def install_server_content(self, server_id: str, project_id: str, kind: str) -> dict[str, Any]:
        task = self._servers.install_content_task(server_id, project_id, kind)
        return {"ok": True, "task": task}

    @guard
    def delete_server_content(self, server_id: str, key: str) -> dict[str, Any]:
        return {"ok": True, **self._servers.delete_content(server_id, key)}

    @guard
    def set_server_resourcepack(self, server_id: str, key: str) -> dict[str, Any]:
        return {"ok": True, **self._servers.set_active_resourcepack(server_id, key)}

    @guard
    def get_server_moderation(self, server_id: str) -> dict[str, Any]:
        return {"ok": True, **self._servers.get_moderation(server_id)}

    @guard
    def server_console_command(self, server_id: str, command: str) -> dict[str, Any]:
        return self._servers.console_command(server_id, command)

    @guard
    def server_player_action(self, server_id: str, action: str, player: str, reason: str = "") -> dict[str, Any]:
        return self._servers.player_action(server_id, action, player, reason)

    @guard
    def get_server_properties(self, server_id: str) -> dict[str, Any]:
        return self._servers.get_properties(server_id)

    @guard
    def save_server_properties(self, server_id: str, values: dict[str, Any]) -> dict[str, Any]:
        return self._servers.save_properties(server_id, values or {})

    @guard
    def list_server_backups(self, server_id: str) -> dict[str, Any]:
        return self._servers.list_backups(server_id)

    @guard
    def create_server_backup(self, server_id: str) -> dict[str, Any]:
        task = self._servers.create_backup_task(server_id)
        return {"ok": True, "task": task}

    @guard
    def delete_server_backup(self, server_id: str, filename: str) -> dict[str, Any]:
        return self._servers.delete_backup(server_id, filename)

    @guard
    def restore_server_backup(self, server_id: str, filename: str) -> dict[str, Any]:
        task = self._servers.restore_backup_task(server_id, filename)
        return {"ok": True, "task": task}

    @guard
    def open_server_backups_folder(self, server_id: str) -> dict[str, Any]:
        return self._servers.open_backups_folder(server_id)

    # ------------------------------------------------------------------ settings / java / diagnostics
    @guard
    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        settings = self._store.save_settings(patch or {})
        return {"ok": True, "settings": settings}

    # ------------------------------------------------------------------ support
    @guard
    def get_support_state(self) -> dict[str, Any]:
        return {"ok": True, **self._support.get_state()}

    @guard
    def get_support_thread(self, ticket_id: int = 0) -> dict[str, Any]:
        return {"ok": True, **self._support.get_thread(int(ticket_id or 0))}

    @guard
    def send_support_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, **self._support.send_message(payload or {})}

    @guard
    def ms_auth_state(self) -> dict[str, Any]:
        return {"ok": True, **self._auth.get_state()}

    @guard
    def start_ms_login(self) -> dict[str, Any]:
        return {"ok": True, **self._auth.start_device_flow()}

    @guard
    def poll_ms_login(self) -> dict[str, Any]:
        return {"ok": True, **self._auth.poll_device_flow()}

    @guard
    def cancel_ms_login(self) -> dict[str, Any]:
        self._auth.cancel_login()
        return {"ok": True, "auth": self._auth.get_state()}

    @guard
    def logout_ms_account(self) -> dict[str, Any]:
        result = self._auth.logout()
        return {"ok": True, "auth": result["auth"], "settings": result["settings"]}

    @guard
    def get_java_list(self, force: bool = False) -> dict[str, Any]:
        extra = [p for p in (self._store.settings.get("java_path"),) if p]
        items = detect_java(self._store.runtimes_dir, extra_paths=extra, force=bool(force))
        return {"ok": True, "javas": items}

    @guard
    def test_java_path(self, path: str) -> dict[str, Any]:
        info = probe_java(path)
        if not info:
            return {"ok": False, "error": "Java не найдена или не запускается. Укажите папку установки Java или путь к java.exe / javaw.exe."}
        return {"ok": True, "java": info}

    @guard
    def test_curseforge(self) -> dict[str, Any]:
        return self._catalog.test_curseforge()

    def shutdown(self) -> None:
        try:
            self._servers.shutdown()
        except Exception:
            pass
        self._mc.shutdown()
