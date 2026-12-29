"""Установка Minecraft и загрузчиков, запуск без консоли, управление содержимым инстансов."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

import requests
from minecraft_launcher_lib import command, install, mod_loader

from . import __version__
from .catalog import IRIS_PROJECT_ID, KINDS, PROJECT_TYPES, Catalog, CatalogError
from .java_env import ensure_java, required_java_major, system_info
from .microsoft_auth import MicrosoftAuth
from .store import Store, validate_nickname
from .tasks import TaskCancelled, TaskManager
from .util import clamp, file_lock, fmt_size, load_json, now_ts, safe_join, safe_filename, save_json, split_args

USER_AGENT = f"MiniLauncher/{__version__} (+local Minecraft launcher; Windows)"
CREATE_NO_WINDOW = 0x08000000
STARTF_USESHOWWINDOW = 0x00000001


def _hidden_startupinfo() -> subprocess.STARTUPINFO:
    si = subprocess.STARTUPINFO()
    si.dwFlags |= STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def offline_uuid(nickname: str) -> str:
    digest = hashlib.md5(("OfflinePlayer:" + nickname).encode("utf-8")).digest()
    return str(uuid.UUID(bytes=digest, version=3))


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False


def _image_data_url(url: str, max_bytes: int = 360_000) -> str:
    if not url:
        return ""
    try:
        resp = requests.get(url, timeout=12, headers={"User-Agent": USER_AGENT}, stream=True)
        resp.raise_for_status()
        raw = bytearray()
        for chunk in resp.iter_content(64 * 1024):
            raw.extend(chunk)
            if len(raw) > max_bytes:
                return ""
        data = bytes(raw)
    except Exception:
        return ""
    if not data:
        return ""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        ctype = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        ctype = "image/jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    else:
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype == "image/jpg":
            ctype = "image/jpeg"
        if ctype not in ("image/png", "image/jpeg", "image/webp"):
            return ""
    encoded = base64.b64encode(data).decode("ascii")
    result = f"data:{ctype};base64,{encoded}"
    return result if len(result) <= 400_000 else ""


def _friendly_install_status(status: str) -> str:
    raw = str(status or "").strip()
    if not raw:
        return ""
    if any(("а" <= ch.lower() <= "я") or ch.lower() == "ё" for ch in raw):
        return raw[:120]
    low = raw.lower()
    if low.startswith("download"):
        return "Загрузка файлов игры…"
    if low.startswith(("install", "setup")):
        return "Установка компонентов…"
    if low.startswith(("extract", "unpack")):
        return "Распаковка файлов…"
    if low.startswith(("check", "verify", "validat")):
        return "Проверка файлов…"
    if low.startswith(("fetch", "resolv", "get ", "request")):
        return "Получение данных версии…"
    if low.startswith(("load", "read", "pars")):
        return "Загрузка данных…"
    if low.startswith(("run", "launch", "start")):
        return "Подготовка запуска…"
    return "Подготовка файлов игры…"


def _friendly_error(exc: BaseException) -> str:
    if isinstance(exc, CatalogError):
        return str(exc)
    if isinstance(exc, subprocess.CalledProcessError):
        details = ""
        for stream in (getattr(exc, "stderr", None), getattr(exc, "stdout", None)):
            if stream:
                text = stream.decode("utf-8", errors="replace") if isinstance(stream, bytes) else str(stream)
                text = text.strip()
                if text:
                    details = text[-500:]
                    break
        return f"Установщик завершился с ошибкой (код {exc.returncode}). {details}".strip()
    if isinstance(exc, requests.RequestException):
        return f"Ошибка сети: {exc}"
    text = str(exc).strip()
    if not text:
        text = exc.__class__.__name__
    return text[:1000]


def _redact_launch_command(cmd: list[str]) -> list[str]:
    sensitive = {"--accessToken", "--clientToken", "--auth_access_token", "--auth_session"}
    out: list[str] = []
    skip = False
    for arg in cmd:
        if skip:
            out.append("***")
            skip = False
            continue
        out.append(arg)
        if arg in sensitive:
            skip = True
    return out


class MinecraftService:
    def __init__(self, store: Store, tasks: TaskManager, catalog: Catalog, auth: MicrosoftAuth | None = None):
        self.store = store
        self.tasks = tasks
        self.catalog = catalog
        self.auth = auth or MicrosoftAuth(store)
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mini-worker")
        self._busy: set[str] = set()
        self._busy_cv = threading.Condition()
        self._serial_queues: dict[str, deque[tuple[str, Callable[[str], Any]]]] = {}
        self._serial_active: set[str] = set()
        self._serial_lock = threading.Lock()
        self._running: dict[str, dict[str, Any]] = {}
        self._running_lock = threading.RLock()
        self._shutdown = threading.Event()

    # ------------------------------------------------------------------ tasks / busy
    def _run_task(self, tid: str, func: Callable[[str], Any]) -> None:
        try:
            current = self.tasks.get(tid)
            if not current or current.get("status") == "cancelled" or self.tasks.cancel_event(tid).is_set():
                self.tasks.cancelled(tid)
                return
            self.tasks.start(tid)
            result = func(tid)
            if self.tasks.cancel_event(tid).is_set():
                self.tasks.cancelled(tid)
            else:
                self.tasks.finish(tid, result=result)
        except TaskCancelled:
            self.tasks.cancelled(tid)
        except Exception as exc:  # noqa: BLE001
            self.tasks.fail(tid, _friendly_error(exc))

    def _serial_next_locked(self, key: str) -> None:
        q = self._serial_queues.get(key)
        if not q:
            self._serial_queues.pop(key, None)
            self._serial_active.discard(key)
            return
        tid, func = q[0]
        self._pool.submit(self._run_serial_job, key, tid, func)

    def _run_serial_job(self, key: str, tid: str, func: Callable[[str], Any]) -> None:
        try:
            self._run_task(tid, func)
        finally:
            with self._serial_lock:
                q = self._serial_queues.get(key)
                if q:
                    if q and q[0][0] == tid:
                        q.popleft()
                    else:
                        self._serial_queues[key] = deque(item for item in q if item[0] != tid)
                    self._serial_next_locked(key)
                else:
                    self._serial_active.discard(key)

    def submit(self, kind: str, title: str, func: Callable[[str], Any], *, queue_key: str | None = None) -> dict[str, Any]:
        task = self.tasks.create(kind, title)
        tid = task["id"]
        if queue_key:
            key = str(queue_key)
            with self._serial_lock:
                q = self._serial_queues.setdefault(key, deque())
                q.append((tid, func))
                if key not in self._serial_active:
                    self._serial_active.add(key)
                    self._serial_next_locked(key)
            return task
        self._pool.submit(self._run_task, tid, func)
        return task

    @contextmanager
    def _busy_instance(self, instance_id: str, *, wait: bool = False):
        with self._busy_cv:
            if wait:
                while instance_id in self._busy:
                    self._busy_cv.wait(timeout=0.5)
            elif instance_id in self._busy:
                raise RuntimeError("Для этого инстанса уже выполняется операция. Дождитесь её завершения.")
            self._busy.add(instance_id)
        try:
            yield
        finally:
            with self._busy_cv:
                self._busy.discard(instance_id)
                self._busy_cv.notify_all()

    def is_busy(self, instance_id: str) -> bool:
        with self._busy_cv:
            if instance_id in self._busy:
                return True
        with self._serial_lock:
            return bool(self._serial_queues.get(instance_id))

    def _log_line(self, instance_id: str, text: str) -> None:
        try:
            path = self.store.logs_dir / "launcher.log"
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{instance_id}] {text}\n")
        except OSError:
            pass

    def _dep_title(self, source: str, project_id: str, title: Any) -> str:
        if title:
            return str(title)
        try:
            info = self._light_meta(source, str(project_id), "mod")
            return str(info.get("title") or project_id)
        except Exception:
            return str(project_id)

    def _bump(self, tid: str, value: float) -> None:
        task = self.tasks.get(tid)
        cur = float((task or {}).get("progress") or 0.0)
        if value > cur:
            self.tasks.update(tid, progress=min(0.97, value))

    # ------------------------------------------------------------------ installing instance
    def install_instance_task(self, instance_id: str) -> dict[str, Any]:
        inst = self.store.get_instance(instance_id)
        return self.submit("install", f"Установка «{inst['name']}»", lambda tid: self._install_instance(tid, instance_id))

    def _install_callback(self, tid: str, state: dict[str, Any]) -> dict[str, Callable]:
        def set_status(status: str) -> None:
            self.tasks.check_cancelled(tid)
            status = str(status or "").strip()
            if not status:
                return
            state["status"] = status
            low = status.lower()
            if "installer" in low or "running" in low or "loading" in low:
                state["phase"] = max(state.get("phase", 0), 0.35)
            elif "librar" in low or "asset" in low or "java" in low:
                state["phase"] = max(state.get("phase", 0), 0.55)
            friendly = _friendly_install_status(status)
            if friendly:
                self.tasks.update(tid, message=friendly[:120])

        def set_max(value: int) -> None:
            try:
                state["max"] = max(1, int(value))
            except (TypeError, ValueError):
                state["max"] = 1

        def set_progress(value: int) -> None:
            self.tasks.check_cancelled(tid)
            try:
                cur = max(0, int(value))
            except (TypeError, ValueError):
                return
            frac = cur / max(1, int(state.get("max") or 1))
            base = float(state.get("phase") or 0.05)
            self._bump(tid, base + 0.28 * min(1.0, frac))

        return {"setStatus": set_status, "setMax": set_max, "setProgress": set_progress}

    def _install_instance(self, tid: str, instance_id: str) -> dict[str, Any]:
        with self._busy_instance(instance_id):
            with self.store.lock_for(instance_id):
                return self._install_locked(tid, instance_id)

    def _install_locked(self, tid: str, instance_id: str) -> dict[str, Any]:
        inst = self.store.get_instance(instance_id)
        game = self.store.ensure_game_dirs(instance_id)
        mc = inst["mc_version"]
        loader = inst["loader"]
        loader_version = inst.get("loader_version") or ""
        self.tasks.update(tid, progress=0.02, message="Проверка версии и загрузчика…")
        self.tasks.log(tid, f"Minecraft {mc}, загрузчик: {loader} {loader_version}".strip())

        if loader != "vanilla" and not loader_version:
            lv_info = self.catalog.loader_versions(loader, mc)
            versions = lv_info.get("versions") or []
            if not versions:
                raise RuntimeError(lv_info.get("note") or f"Не удалось подобрать версию {loader} для Minecraft {mc}")
            loader_version = versions[0]
            inst["loader_version"] = loader_version
            self.store.save_instance(inst)
            self.tasks.log(tid, f"Выбрана версия загрузчика: {loader_version}")

        required_major = required_java_major(mc)
        java = ensure_java(
            self.store.runtimes_dir,
            required_major,
            custom_path=inst.get("java_path") or self.store.settings.get("java_path") or "",
            auto_download=bool(self.store.settings.get("auto_download_java", True)),
            task_id=tid,
            tasks=self.tasks,
        )
        self.tasks.log(tid, f"Java: {java['name']} ({java['version']}), {java['java_path']}")

        state: dict[str, Any] = {"phase": 0.05, "max": 1, "status": ""}
        cb = self._install_callback(tid, state)
        self._bump(tid, 0.06)

        if loader == "vanilla":
            install.install_minecraft_version(mc, str(game), callback=cb)
            version_id = mc
        else:
            ml = mod_loader.get_mod_loader(loader)
            version_id = ml.install(mc, str(game), loader_version=loader_version, callback=cb, java=java["java_path"])
            if not version_id:
                version_id = ml.get_installed_version(mc, loader_version)

        version_json = game / "versions" / version_id / f"{version_id}.json"
        if not version_json.is_file():
            raise RuntimeError("Установка завершилась, но файл версии не найден. Попробуйте ещё раз.")

        inst = self.store.get_instance(instance_id)
        inst["installed"] = True
        inst["version_id"] = version_id
        inst["loader_version"] = loader_version if loader != "vanilla" else ""
        inst["last_exit"] = None
        self.store.save_instance(inst)
        self.store.update_size(instance_id)
        self.tasks.log(tid, f"Установлено: {version_id}")
        return {"instance_id": instance_id, "version_id": version_id, "loader": loader, "mc_version": mc}

    # ------------------------------------------------------------------ launching
    def launch_instance_task(self, instance_id: str) -> dict[str, Any]:
        inst = self.store.get_instance(instance_id)
        return self.submit("launch", f"Запуск «{inst['name']}»", lambda tid: self._launch(tid, instance_id))

    def _pick_java_for_instance(self, tid: str, inst: dict[str, Any], game: Path, version_id: str) -> dict[str, Any]:
        version_json = None
        vj = game / "versions" / version_id / f"{version_id}.json"
        try:
            import json

            version_json = json.loads(vj.read_text(encoding="utf-8"))
        except Exception:
            version_json = None
        required_major = required_java_major(inst.get("mc_version") or "", version_json)
        return ensure_java(
            self.store.runtimes_dir,
            required_major,
            custom_path=inst.get("java_path") or self.store.settings.get("java_path") or "",
            auto_download=bool(self.store.settings.get("auto_download_java", True)),
            task_id=tid,
            tasks=self.tasks,
        )

    @staticmethod
    def _set_fullscreen(game: Path, enabled: bool) -> None:
        path = game / "options.txt"
        lines: list[str] = []
        if path.is_file():
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
        elif not enabled:
            return
        found = False
        for i, line in enumerate(lines):
            if line.startswith("fullscreen:"):
                lines[i] = f"fullscreen:{'true' if enabled else 'false'}"
                found = True
        if not found and enabled:
            lines.append("fullscreen:true")
        try:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass

    def resolve_launch_identity(self, inst: dict[str, Any]) -> dict[str, Any]:
        auth_mode = str(self.store.settings.get("auth_mode") or "offline").strip().lower()
        if auth_mode == "microsoft":
            account = self.auth.ensure_account()
            nick = str(account.get("name") or "").strip()
            uid = str(account.get("id") or "").strip()
            token = str(account.get("mc_access_token") or "").strip()
            if not nick or not uid or not token:
                raise RuntimeError("Аккаунт Microsoft не содержит данных профиля Minecraft. Войдите через Microsoft заново.")
            return {"username": nick, "uuid": uid, "token": token, "offline": False}
        nick = (inst.get("profile_nickname") or "").strip() or str(self.store.settings.get("nickname") or "Steve")
        try:
            nick = validate_nickname(nick)
        except ValueError:
            nick = "Steve"
        return {"username": nick, "uuid": offline_uuid(nick), "token": "0", "offline": True}

    def _runtime_dir(self) -> Path:
        path = self.store.data_dir / "runtime" / "minecraft"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _runtime_path(self, instance_id: str) -> Path:
        tag = hashlib.sha1(str(instance_id).encode("utf-8")).hexdigest()[:20]
        return self._runtime_dir() / f"{tag}.json"

    def _shared_running_map(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        rdir = self._runtime_dir()
        for path in rdir.glob("*.json"):
            data = load_json(path, None)
            if not isinstance(data, dict):
                continue
            iid = str(data.get("instance_id") or "")
            pid = int(data.get("pid") or 0)
            if iid and _pid_alive(pid):
                out[iid] = {
                    "pid": pid,
                    "started_at": float(data.get("started_at") or 0),
                    "username": str(data.get("username") or ""),
                    "launcher_pid": int(data.get("launcher_pid") or 0),
                }
            else:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        return out

    def _write_runtime(self, instance_id: str, info: dict[str, Any]) -> None:
        try:
            save_json(self._runtime_path(instance_id), {"instance_id": instance_id, **info})
        except Exception:
            pass

    def _remove_runtime(self, instance_id: str, pid: int | None = None) -> None:
        try:
            path = self._runtime_path(instance_id)
            if pid is not None:
                data = load_json(path, None)
                if isinstance(data, dict) and int(data.get("pid") or 0) not in (0, int(pid)):
                    return
            path.unlink(missing_ok=True)
        except Exception:
            pass

    def running_info(self, instance_id: str) -> dict[str, Any] | None:
        with self._running_lock:
            cur = self._running.get(instance_id)
            if cur:
                return {"pid": int(cur["pid"]), "started_at": float(cur.get("started_at") or 0), "username": str(cur.get("username") or ""), "launcher_pid": os.getpid()}
        return self._shared_running_map().get(instance_id)

    def _launch(self, tid: str, instance_id: str) -> dict[str, Any]:
        tag = hashlib.sha1(str(instance_id).encode("utf-8")).hexdigest()[:20]
        lock_path = self.store.locks_dir / f"launch-{tag}.lock"
        try:
            with file_lock(lock_path, timeout=0.25):
                info = self.running_info(instance_id)
                if info:
                    own = int(info.get("launcher_pid") or 0) == os.getpid()
                    raise RuntimeError("Minecraft в этом инстансе уже запущен" + ("" if own else " в другом окне лаунчера"))
                return self._launch_inner(tid, instance_id)
        except TimeoutError:
            raise RuntimeError("Запуск этого инстанса уже выполняется в другом окне лаунчера")

    def _launch_inner(self, tid: str, instance_id: str) -> dict[str, Any]:
        with self._running_lock:
            if instance_id in self._running:
                raise RuntimeError("Minecraft в этом инстансе уже запущен")
        with self._busy_instance(instance_id):
            with self.store.lock_for(instance_id):
                inst = self.store.get_instance(instance_id)
                game = self.store.ensure_game_dirs(instance_id)
                version_id = inst.get("version_id") or ""
                need_install = not inst.get("installed") or not version_id or not (game / "versions" / version_id / f"{version_id}.json").is_file()
                if need_install:
                    self.tasks.update(tid, message="Первый запуск: скачиваю Minecraft…")
                    self._install_locked(tid, instance_id)
                    inst = self.store.get_instance(instance_id)
                    version_id = inst["version_id"]

                self.tasks.update(tid, progress=0.9, message="Подготовка Java…")
                java = self._pick_java_for_instance(tid, inst, game, version_id)
                self.tasks.log(tid, f"Java для запуска: {java['javaw_path'] or java['java_path']}")

                identity = self.resolve_launch_identity(inst)
                nick = identity["username"]
                uid = identity["uuid"]
                token = identity["token"]
                offline = bool(identity["offline"])

                info = system_info()
                memory = clamp(int(inst.get("memory_mb") or 2048), 512, max(1024, info["ram_total_mb"] - 512))
                jvm_args = [f"-Xmx{int(memory)}M", f"-Xms{min(512, int(memory))}M"] + split_args(inst.get("jvm_args"))
                self._set_fullscreen(game, bool(inst.get("fullscreen")))

                javaw = java.get("javaw_path") or java.get("java_path")
                if javaw.lower().endswith("java.exe"):
                    candidate = Path(javaw).with_name("javaw.exe")
                    if candidate.is_file():
                        javaw = str(candidate)

                options: dict[str, Any] = {
                    "username": nick,
                    "uuid": uid,
                    "token": token,
                    "executablePath": javaw,
                    "defaultExecutablePath": javaw,
                    "jvmArguments": jvm_args,
                    "launcherName": "mini-launcher",
                    "launcherVersion": __version__,
                    "gameDirectory": str(game),
                    "demo": False,
                    "enableLoggingConfig": True,
                }
                if inst.get("resolution_enabled"):
                    options["customResolution"] = True
                    options["resolutionWidth"] = str(int(inst.get("resolution_width") or 1280))
                    options["resolutionHeight"] = str(int(inst.get("resolution_height") or 720))
                host = (inst.get("server_host") or "").strip()
                if host:
                    options["server"] = host
                    options["port"] = str(inst.get("server_port") or "25565")

                self.tasks.update(tid, message="Сборка команды запуска…")
                cmd = command.get_minecraft_command(version_id, str(game), options)
                if cmd:
                    exe = Path(cmd[0]).name.lower()
                    if not exe.startswith("javaw"):
                        cmd[0] = javaw
                extra = split_args(inst.get("game_args"))
                if extra:
                    cmd.extend(extra)

                log_path = self.store.logs_dir / f"game-{instance_id}.log"
                log_file = open(log_path, "ab", buffering=0)
                header = f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} | {inst['name']} | {version_id} | {nick} =====\n"
                safe_cmd = " ".join(f'"{a}"' if " " in a else a for a in _redact_launch_command(cmd))
                log_file.write((header + safe_cmd + "\n").encode("utf-8", errors="replace"))
                try:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(game),
                        stdin=subprocess.DEVNULL,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        creationflags=CREATE_NO_WINDOW,
                        startupinfo=_hidden_startupinfo(),
                        close_fds=True,
                    )
                except Exception:
                    log_file.close()
                    raise
                started = now_ts()
                with self._running_lock:
                    self._running[instance_id] = {"pid": proc.pid, "started_at": started, "username": nick, "process": proc, "log_path": str(log_path)}
                self._write_runtime(instance_id, {"pid": proc.pid, "started_at": started, "username": nick, "launcher_pid": os.getpid()})
                inst["last_played"] = started
                inst["last_exit"] = None
                self.store.save_instance(inst)
                self._log_line(instance_id, f"Запуск {version_id} (PID {proc.pid}), пользователь {nick} ({'офлайн' if offline else 'Microsoft'})")
                threading.Thread(target=self._monitor_process, args=(instance_id, proc, log_file, started, log_path), daemon=True, name=f"mc-monitor-{instance_id}").start()
                return {"instance_id": instance_id, "pid": proc.pid, "username": nick, "version_id": version_id, "log_path": str(log_path), "offline": offline}

    def _monitor_process(self, instance_id: str, proc: subprocess.Popen, log_file: Any, started: float, log_path: Path) -> None:
        try:
            code = proc.wait()
        except Exception:
            code = -1
        try:
            log_file.write(f"\n===== Игра завершена с кодом {code} =====\n".encode("utf-8"))
            log_file.close()
        except Exception:
            pass
        with self._running_lock:
            cur = self._running.get(instance_id)
            if cur and cur.get("pid") == proc.pid:
                self._running.pop(instance_id, None)
        self._remove_runtime(instance_id, proc.pid)
        try:
            inst = self.store.get_instance(instance_id)
            inst["play_time_seconds"] = int(inst.get("play_time_seconds") or 0) + max(0, int(time.time() - started))
            inst["last_exit"] = {"code": int(code), "at": now_ts()}
            self.store.save_instance(inst)
        except Exception:
            pass
        self._log_line(instance_id, f"Игра завершена, код {code}")

    def running_map(self) -> dict[str, dict[str, Any]]:
        out = self._shared_running_map()
        with self._running_lock:
            for iid, x in self._running.items():
                out[iid] = {"pid": x["pid"], "started_at": x["started_at"], "username": x.get("username", "")}
        return {iid: {"pid": x["pid"], "started_at": x["started_at"], "username": x.get("username", "")} for iid, x in out.items()}

    def is_running(self, instance_id: str) -> bool:
        return bool(self.running_info(instance_id))

    def stop_instance(self, instance_id: str) -> dict[str, Any]:
        with self._running_lock:
            cur = self._running.get(instance_id)
        if not cur:
            shared = self._shared_running_map().get(instance_id)
            if not shared:
                return {"ok": False, "error": "Minecraft в этом инстансе не запущен"}
            cur = {"pid": shared["pid"], "process": None}
        pid = cur["pid"]
        proc = cur.get("process")
        self._log_line(instance_id, f"Мягкая остановка игры (PID {pid})")
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid)],
                capture_output=True,
                timeout=8,
                creationflags=CREATE_NO_WINDOW,
                startupinfo=_hidden_startupinfo(),
            )
        except Exception:
            pass
        graceful = False
        if proc is not None:
            try:
                proc.wait(timeout=8)
                graceful = proc.poll() is not None
            except subprocess.TimeoutExpired:
                graceful = False
        if not graceful:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    timeout=10,
                    creationflags=CREATE_NO_WINDOW,
                    startupinfo=_hidden_startupinfo(),
                )
            except Exception as exc:
                return {"ok": False, "error": f"Не удалось остановить игру: {exc}"}
            if proc is not None:
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        self._remove_runtime(instance_id, pid)
        if graceful:
            self._log_line(instance_id, f"Игра закрыта штатно (PID {pid})")
            return {"ok": True, "message": "Игра закрыта"}
        self._log_line(instance_id, f"Игра остановлена принудительно (PID {pid})")
        return {"ok": True, "message": "Игра остановлена"}

    def shutdown(self) -> None:
        self._shutdown.set()
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    # ------------------------------------------------------------------ folders / logs
    def open_folder(self, instance_id: str, subpath: str = "") -> dict[str, Any]:
        game = self.store.ensure_game_dirs(instance_id)
        allowed = {"": game, "mods": game / "mods", "resourcepacks": game / "resourcepacks", "shaderpacks": game / "shaderpacks", "saves": game / "saves", "logs": game / "logs"}
        if subpath not in allowed:
            raise ValueError("Неизвестная папка")
        target = allowed[subpath]
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))  # noqa: S606
        return {"ok": True, "path": str(target)}

    def close_folders(self, instance_id: str) -> dict[str, Any]:
        game = str(self.store.game_dir(instance_id).resolve())
        script = (
            "$prefix = '" + game.replace("'", "''") + "';\n"
            "$shell = New-Object -ComObject Shell.Application;\n"
            "$count = 0;\n"
            "foreach ($w in @($shell.Windows())) {\n"
            "  try {\n"
            "    $p = $w.Document.Folder.Self.Path;\n"
            "    if ($p -and ($p -ieq $prefix -or $p.StartsWith($prefix + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { $w.Quit(); $count++ }\n"
            "  } catch {}\n"
            "}\n"
            "Write-Output $count\n"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                capture_output=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
                startupinfo=_hidden_startupinfo(),
            )
            out = proc.stdout.decode("utf-8", errors="replace").strip().splitlines()
            count = int(out[-1]) if out and out[-1].strip().isdigit() else 0
            return {"ok": True, "closed": count, "message": f"Закрыто окон проводника: {count}" if count else "Окна этой папки не найдены"}
        except Exception as exc:
            return {"ok": False, "error": f"Не удалось закрыть папки: {exc}"}

    def get_game_log(self, instance_id: str, tail: int = 160) -> dict[str, Any]:
        self.store.get_instance(instance_id)
        path = self.store.logs_dir / f"game-{instance_id}.log"
        if not path.is_file():
            return {"ok": True, "text": "", "path": str(path)}
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {"ok": False, "error": str(exc), "text": "", "path": str(path)}
        lines = text.splitlines()[-max(10, int(tail)):]
        return {"ok": True, "text": "\n".join(lines), "path": str(path)}

    # ------------------------------------------------------------------ content
    def _actual_variants(self, folder: Path, base_name: str) -> tuple[Path, Path]:
        return folder / base_name, folder / (base_name + ".disabled")

    def _find_actual(self, folder: Path, base_name: str) -> tuple[Path | None, bool]:
        enabled_path, disabled_path = self._actual_variants(folder, base_name)
        if enabled_path.exists():
            return enabled_path, True
        if disabled_path.exists():
            return disabled_path, False
        return None, True

    def get_content(self, instance_id: str) -> dict[str, Any]:
        self.store.get_instance(instance_id)
        game = self.store.ensure_game_dirs(instance_id)
        registry = self.store.load_registry(instance_id)
        items_by_key = registry.get("items") or {}
        groups: dict[str, list[dict[str, Any]]] = {"mods": [], "resourcepacks": [], "shaderpacks": []}
        seen_bases: dict[str, set[str]] = {"mods": set(), "resourcepacks": set(), "shaderpacks": set()}

        for folder_name in groups:
            folder = game / folder_name
            if not folder.is_dir():
                continue
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") or entry.name.endswith(".part"):
                    continue
                low = entry.name.lower()
                is_dir = entry.is_dir()
                if folder_name == "mods":
                    if is_dir or not (low.endswith(".jar") or low.endswith(".jar.disabled")):
                        continue
                else:
                    if not is_dir and not (low.endswith(".zip") or low.endswith(".zip.disabled") or low.endswith(".jar") or low.endswith(".jar.disabled")):
                        continue
                disabled = low.endswith(".disabled")
                base = entry.name[:-9] if disabled else entry.name
                try:
                    base = safe_filename(base)
                except ValueError:
                    continue
                if base in seen_bases[folder_name]:
                    continue
                seen_bases[folder_name].add(base)
                reg_key = None
                reg = None
                for k, v in items_by_key.items():
                    if v.get("kind") == folder_name and v.get("filename") == base:
                        reg_key, reg = k, v
                        break
                if reg is None:
                    # Ищем по имени без учёта регистра
                    for k, v in items_by_key.items():
                        if v.get("kind") == folder_name and str(v.get("filename") or "").lower() == base.lower():
                            reg_key, reg = k, v
                            break
                try:
                    size = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file()) if is_dir else entry.stat().st_size
                except OSError:
                    size = 0
                title = (reg or {}).get("title") or (base[:-4] if base.lower().endswith((".jar", ".zip")) else base)
                item = {
                    "key": reg_key or f"manual:{folder_name}:{base}",
                    "registered": reg is not None,
                    "source": (reg or {}).get("source") or "manual",
                    "project_id": (reg or {}).get("project_id") or "",
                    "project_type": (reg or {}).get("project_type") or ({"mods": "mod", "resourcepacks": "resourcepack", "shaderpacks": "shader"}[folder_name]),
                    "kind": folder_name,
                    "title": title,
                    "filename": base,
                    "actual_name": entry.name,
                    "enabled": not disabled,
                    "is_dir": is_dir,
                    "size": size,
                    "size_h": fmt_size(size),
                    "version_number": (reg or {}).get("version_number") or "",
                    "version_name": (reg or {}).get("version_name") or "",
                    "version_id": (reg or {}).get("version_id") or "",
                    "icon_url": (reg or {}).get("icon_url") or "",
                    "author": (reg or {}).get("author") or "",
                    "auto": bool((reg or {}).get("auto")),
                    "installed_at": (reg or {}).get("installed_at") or 0,
                    "url": (reg or {}).get("url") or "",
                    "categories": list((reg or {}).get("categories") or []),
                }
                groups[folder_name].append(item)
            groups[folder_name].sort(key=lambda x: (not x["enabled"], x["title"].lower()))
        missing_pids = {
            str(it.get("project_id"))
            for arr in groups.values()
            for it in arr
            if it.get("registered") and it.get("source") == "modrinth" and it.get("project_id") and not it.get("categories")
        }
        if missing_pids:
            try:
                cats_map = self.catalog.mr_project_categories(sorted(missing_pids))
            except Exception:
                cats_map = {}
            if cats_map:
                changed = False
                for arr in groups.values():
                    for it in arr:
                        pid = str(it.get("project_id") or "")
                        cats = cats_map.get(pid)
                        if cats and not it.get("categories"):
                            it["categories"] = cats
                            reg_item = items_by_key.get(it.get("key"))
                            if isinstance(reg_item, dict):
                                reg_item["categories"] = cats
                                changed = True
                if changed:
                    try:
                        self.store.save_registry(instance_id, registry)
                    except Exception:
                        pass
        counts = {k: len(v) for k, v in groups.items()}
        manual_count = sum(1 for arr in groups.values() for x in arr if x["source"] == "manual" or not x["registered"])
        detectable_count = sum(1 for arr in groups.values() for x in arr if not x["is_dir"] and (x["source"] == "manual" or not x["registered"]))
        return {
            "instance_id": instance_id,
            "groups": groups,
            "counts": counts,
            "manual_count": manual_count,
            "detectable_count": detectable_count,
            "folder": str(game),
            "total_size": sum(x["size"] for arr in groups.values() for x in arr),
        }

    def recognize_content(self, instance_id: str, force: bool = False, kinds: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
        """Определяет импортированные моды, ресурспаки и шейдеры как проекты Modrinth по SHA1."""
        self.store.get_instance(instance_id)
        chosen = [k for k in ("mods", "resourcepacks", "shaderpacks") if not kinds or k in kinds]
        data = self.get_content(instance_id)
        game = self.store.ensure_game_dirs(instance_id)
        registry = self.store.load_registry(instance_id)
        old_unmatched = registry.get("unmatched") if isinstance(registry.get("unmatched"), dict) else {}
        now = now_ts()
        cached_unmatched: list[dict[str, Any]] = []
        candidates: list[dict[str, Any]] = []
        for kind in chosen:
            for item in data["groups"].get(kind) or []:
                if item["registered"] and item["source"] != "manual":
                    continue
                if item["is_dir"]:
                    continue
                path, _enabled = self._find_actual(game / kind, item["filename"])
                if path is None or not path.is_file():
                    continue
                try:
                    st = path.stat()
                except OSError:
                    continue
                cache_key = f"{kind}:{item['filename'].lower()}"
                cached = old_unmatched.get(cache_key) or {}
                if (
                    not force
                    and cached.get("sha1")
                    and cached.get("size") == st.st_size
                    and cached.get("mtime_ns") == st.st_mtime_ns
                    and now - float(cached.get("checked_at") or 0) < 86400
                ):
                    cached_unmatched.append({"cache_key": cache_key, "record": cached})
                    continue
                candidates.append(
                    {
                        "item": item,
                        "kind": kind,
                        "path": path,
                        "stat": st,
                        "cache_key": cache_key,
                    }
                )

        hash_to_candidates: dict[str, list[dict[str, Any]]] = {}
        new_unmatched: dict[str, dict[str, Any]] = {c["cache_key"]: c["record"] for c in cached_unmatched}

        for cand in candidates:
            try:
                digest = self._file_sha1(cand["path"])
            except OSError:
                continue
            cand["sha1"] = digest
            hash_to_candidates.setdefault(digest, []).append(cand)

        found = self.catalog.mr_versions_by_hashes(list(hash_to_candidates)) if hash_to_candidates else {}
        project_ids = sorted({str(v.get("project_id")) for v in found.values() if v.get("project_id")})
        infos: dict[str, dict[str, Any]] = {}
        if project_ids:
            with ThreadPoolExecutor(max_workers=min(6, len(project_ids)), thread_name_prefix="mini-meta") as pool:
                futures = {pool.submit(self.catalog._mr_project_light, pid): pid for pid in project_ids}
                for fut, pid in futures.items():
                    try:
                        infos[pid] = fut.result()
                    except Exception:
                        infos[pid] = {"project_id": pid, "title": pid, "slug": pid, "icon_url": "", "project_type": "mod", "source": "modrinth"}

        proposals: list[dict[str, Any]] = []
        for digest, version in found.items():
            pid = str(version.get("project_id") or "")
            if not pid:
                continue
            for cand in hash_to_candidates.get(digest, []):
                item = cand["item"]
                kind = cand["kind"]
                ptype = {"mods": "mod", "resourcepacks": "resourcepack", "shaderpacks": "shader"}.get(kind, "mod")
                info = infos.get(pid) or {}
                slug = info.get("slug") or pid
                proposals.append(
                    {
                        "cache_key": cand["cache_key"],
                        "item": item,
                        "kind": kind,
                        "path": cand["path"],
                        "stat": cand["stat"],
                        "sha1": digest,
                        "project_id": pid,
                        "project_type": ptype,
                        "slug": slug,
                        "title": info.get("title") or item["title"],
                        "icon_url": info.get("icon_url") or "",
                        "url": f"https://modrinth.com/{ptype}/{slug}",
                        "version": version,
                    }
                )

        recognized = 0
        handled_hashes: set[str] = set()
        with self.store.lock_for(instance_id):
            registry = self.store.load_registry(instance_id)
            items = registry.setdefault("items", {})
            occupied = {
                (str(v.get("kind") or ""), str(v.get("filename") or "").lower())
                for v in items.values()
                if v.get("source") != "manual"
            }
            for prop in proposals:
                key = self.store.registry_key("modrinth", prop["project_id"])
                pair = (prop["kind"], prop["item"]["filename"].lower())
                if key in items or pair in occupied:
                    handled_hashes.add(prop["sha1"])
                    rec = new_unmatched.get(prop["cache_key"])
                    if not rec:
                        new_unmatched[prop["cache_key"]] = {
                            "sha1": prop["sha1"],
                            "size": prop["stat"].st_size,
                            "mtime_ns": prop["stat"].st_mtime_ns,
                            "checked_at": now,
                        }
                    continue
                if prop["item"]["source"] == "manual" or prop["item"]["key"].startswith("manual:"):
                    for k in [k for k, v in items.items() if v.get("source") == "manual" and v.get("kind") == prop["kind"] and str(v.get("filename") or "").lower() == prop["item"]["filename"].lower()]:
                        items.pop(k, None)
                version = prop["version"] or {}
                items[key] = {
                    "source": "modrinth",
                    "project_id": prop["project_id"],
                    "slug": prop["slug"],
                    "title": prop["title"],
                    "icon_url": prop["icon_url"],
                    "author": "",
                    "url": prop["url"],
                    "kind": prop["kind"],
                    "project_type": prop["project_type"],
                    "filename": prop["item"]["filename"],
                    "version_id": str(version.get("version_id") or ""),
                    "version_number": version.get("version_number") or "",
                    "version_name": version.get("name") or "",
                    "installed_at": float(prop["stat"].st_mtime),
                    "auto": False,
                }
                occupied.add(pair)
                handled_hashes.add(prop["sha1"])
                new_unmatched.pop(prop["cache_key"], None)
                recognized += 1

            for digest, cand_list in hash_to_candidates.items():
                if digest in found and digest in handled_hashes:
                    continue
                for cand in cand_list:
                    new_unmatched[cand["cache_key"]] = {
                        "sha1": digest if digest in found else "",
                        "size": cand["stat"].st_size,
                        "mtime_ns": cand["stat"].st_mtime_ns,
                        "checked_at": now,
                    }

            if new_unmatched:
                registry["unmatched"] = new_unmatched
            else:
                registry.pop("unmatched", None)
            self.store.save_registry(instance_id, registry)

        result = self.get_content(instance_id)
        result["recognized"] = recognized
        result["checked"] = len(candidates)
        return result

    @staticmethod
    def _file_sha1(path: Path) -> str:
        digest = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def check_updates_task(self, instance_id: str) -> dict[str, Any]:
        inst = self.store.get_instance(instance_id)
        return self.submit("updates", f"Проверка обновлений: {inst['name']}", lambda tid: self._check_updates(tid, instance_id))

    def _check_updates(self, tid: str, instance_id: str) -> dict[str, Any]:
        warnings: list[str] = []
        not_checked: list[str] = []
        with self._busy_instance(instance_id):
            inst = self.store.get_instance(instance_id)
            mc = str(inst.get("mc_version") or "")
            loader = str(inst.get("loader") or "vanilla")
            self.tasks.update(tid, progress=0.03, message="Распознавание импортированных модов…")
            try:
                self.recognize_content(instance_id, kinds=("mods",))
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Не удалось распознать импортированные моды: {_friendly_error(exc)}")

            self.tasks.check_cancelled(tid)
            data = self.get_content(instance_id)
            mods = data["groups"].get("mods") or []
            mod_items = [it for it in mods if it.get("registered") and it.get("source") == "modrinth"]
            enabled_mods = [it for it in mod_items if it.get("enabled")]
            unrecognized = [it for it in mods if it.get("enabled") and (it.get("source") != "modrinth" or not it.get("registered"))]
            if unrecognized:
                names = ", ".join(it.get("title") or it.get("filename") or "?" for it in unrecognized[:4])
                suffix = " и др." if len(unrecognized) > 4 else ""
                warnings.append(f"Не удалось проверить {len(unrecognized)} мод(ов), не распознанных как проекты Modrinth: {names}{suffix}.")

            updates: list[dict[str, Any]] = []
            missing_dependencies: list[dict[str, Any]] = []
            if not enabled_mods:
                result = {
                    "instance_id": instance_id,
                    "checked": 0,
                    "updates": [],
                    "missing_dependencies": [],
                    "warnings": warnings,
                    "checked_at": now_ts(),
                }
                self.tasks.finish(tid, result=result)
                return result

            if loader not in ("fabric", "quilt", "forge", "neoforge"):
                warnings.append("В Vanilla-инстансе моды не загружаются — проверьте загрузчик или создайте инстанс Fabric/Forge/NeoForge/Quilt.")
                result = {
                    "instance_id": instance_id,
                    "checked": 0,
                    "updates": [],
                    "missing_dependencies": [],
                    "warnings": warnings,
                    "checked_at": now_ts(),
                }
                self.tasks.finish(tid, result=result)
                return result

            game = self.store.ensure_game_dirs(instance_id)
            hash_by_project: dict[str, str] = {}
            for idx, item in enumerate(enabled_mods):
                self.tasks.check_cancelled(tid)
                pid = str(item.get("project_id") or "")
                if not pid:
                    continue
                actual, _enabled = self._find_actual(game / "mods", safe_filename(str(item.get("filename") or "")))
                if actual is None or not actual.is_file():
                    not_checked.append(item.get("title") or pid)
                    continue
                try:
                    hash_by_project[pid] = self._file_sha1(actual)
                except OSError as exc:
                    not_checked.append(item.get("title") or pid)
                    warnings.append(f"Не удалось прочитать «{item.get('title') or item.get('filename')}»: {exc}")
                if idx % 10 == 0:
                    self.tasks.update(tid, progress=0.06 + 0.18 * (idx / max(1, len(enabled_mods))), message="Проверка хэшей модов…")

            version_ids = [str(it.get("version_id") or "") for it in enabled_mods if it.get("version_id")]
            self.tasks.update(tid, progress=0.26, message="Получение сведений об установленных версиях…")
            current_versions = self.catalog.mr_versions_by_ids(version_ids) if version_ids else {}
            self.tasks.check_cancelled(tid)
            self.tasks.update(tid, progress=0.4, message="Проверка доступных обновлений на Modrinth…")
            latest_by_hash = self.catalog.mr_latest_by_hashes(list(hash_by_project.values()), mc, loader)

            items_by_pid = {str(it.get("project_id")): it for it in mod_items}
            pending_stable: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]] = []

            for item in enabled_mods:
                pid = str(item.get("project_id") or "")
                sha1 = hash_by_project.get(pid)
                if not pid or not sha1:
                    continue
                latest = latest_by_hash.get(sha1)
                cur_id = str(item.get("version_id") or "")
                cur_meta = current_versions.get(cur_id)
                if not latest:
                    not_checked.append(item.get("title") or pid)
                    continue
                if str(latest.get("version_id") or "") == cur_id:
                    continue
                if mc and mc not in (latest.get("game_versions") or []):
                    continue
                lset = {str(x).lower() for x in (latest.get("loaders") or [])}
                allowed = {"fabric", "quilt"} if loader == "quilt" else {loader}
                if not (lset & allowed):
                    continue
                cur_type = str((cur_meta or {}).get("version_type") or "release")
                new_type = str(latest.get("version_type") or "release")
                if new_type != "release" and cur_type == "release":
                    pending_stable.append((item, latest, cur_meta))
                    continue
                cur_date = str((cur_meta or {}).get("date_published") or "")
                new_date = str(latest.get("date_published") or "")
                if cur_meta and cur_date and new_date and new_date <= cur_date:
                    continue
                updates.append(self._update_entry(item, latest, cur_meta))

            if pending_stable:
                self.tasks.update(tid, progress=0.65, message="Поиск стабильных версий обновлений…")
                with ThreadPoolExecutor(max_workers=min(4, len(pending_stable)), thread_name_prefix="mini-stable") as pool:
                    futures = {}
                    for item, latest, cur_meta in pending_stable:
                        pid = str(item.get("project_id") or "")
                        futures[pool.submit(self.catalog.mr_versions, pid, mc, loader, "mod")] = (item, latest, cur_meta)
                    for fut, (item, latest, cur_meta) in futures.items():
                        self.tasks.check_cancelled(tid)
                        try:
                            versions = fut.result()
                        except Exception as exc:  # noqa: BLE001
                            warnings.append(f"Не удалось проверить стабильную версию «{item.get('title') or item.get('project_id')}»: {_friendly_error(exc)}")
                            continue
                        stable = next((v for v in versions if str(v.get("version_type") or "release") == "release"), None)
                        if not stable:
                            continue
                        cur_id = str(item.get("version_id") or "")
                        if str(stable.get("version_id") or "") == cur_id:
                            continue
                        cur_date = str((cur_meta or {}).get("date_published") or "")
                        new_date = str(stable.get("date_published") or "")
                        if cur_meta and cur_date and new_date and new_date <= cur_date:
                            continue
                        updates.append(self._update_entry(item, stable, cur_meta))

            updates.sort(key=lambda x: str(x.get("title") or "").lower())

            # Обязательные зависимости установленных версий
            self.tasks.update(tid, progress=0.78, message="Проверка обязательных зависимостей…")
            missing_map: dict[str, dict[str, Any]] = {}
            disabled_map: dict[str, dict[str, Any]] = {}
            missing_version_meta: list[str] = []
            for item in enabled_mods:
                self.tasks.check_cancelled(tid)
                cur_id = str(item.get("version_id") or "")
                cur_meta = current_versions.get(cur_id)
                if not cur_meta:
                    missing_version_meta.append(item.get("title") or item.get("project_id") or "?")
                    continue
                for dep in cur_meta.get("dependencies") or []:
                    if str(dep.get("type") or "") != "required":
                        continue
                    pid = str(dep.get("project_id") or "")
                    if not pid or pid == str(item.get("project_id") or ""):
                        continue
                    installed_dep = items_by_pid.get(pid)
                    if installed_dep:
                        if not installed_dep.get("enabled"):
                            rec = disabled_map.setdefault(
                                pid,
                                {
                                    "project_id": pid,
                                    "title": installed_dep.get("title") or pid,
                                    "icon_url": installed_dep.get("icon_url") or "",
                                    "url": installed_dep.get("url") or f"https://modrinth.com/mod/{pid}",
                                    "version_id": installed_dep.get("version_id") or "",
                                    "state": "disabled",
                                    "required_by": [],
                                },
                            )
                            if item.get("title") not in rec["required_by"]:
                                rec["required_by"].append(item.get("title") or str(item.get("project_id") or "?"))
                        continue
                    rec = missing_map.setdefault(
                        pid,
                        {
                            "project_id": pid,
                            "title": pid,
                            "slug": "",
                            "icon_url": "",
                            "url": f"https://modrinth.com/mod/{pid}",
                            "version_id": dep.get("version_id") or "",
                            "state": "missing",
                            "required_by": [],
                        },
                    )
                    if dep.get("version_id") and not rec.get("version_id"):
                        rec["version_id"] = dep.get("version_id")
                    parent_title = item.get("title") or str(item.get("project_id") or "?")
                    if parent_title not in rec["required_by"]:
                        rec["required_by"].append(parent_title)

            if missing_map:
                with ThreadPoolExecutor(max_workers=min(6, len(missing_map)), thread_name_prefix="mini-depmeta") as pool:
                    futures = {pool.submit(self.catalog._mr_project_light, pid): pid for pid in missing_map}
                    for fut, pid in futures.items():
                        try:
                            info = fut.result()
                        except Exception:
                            info = {}
                        rec = missing_map[pid]
                        rec["title"] = info.get("title") or rec["title"]
                        rec["slug"] = info.get("slug") or ""
                        rec["icon_url"] = info.get("icon_url") or ""
                        rec["url"] = f"https://modrinth.com/mod/{info.get('slug') or pid}"

            missing_dependencies = sorted(list(missing_map.values()) + list(disabled_map.values()), key=lambda x: str(x.get("title") or "").lower())
            if not_checked:
                names = ", ".join(not_checked[:4]) + (" и др." if len(not_checked) > 4 else "")
                warnings.append(f"Не удалось проверить обновления для {len(not_checked)} мод(ов): {names}.")
            if missing_version_meta:
                names = ", ".join(missing_version_meta[:4]) + (" и др." if len(missing_version_meta) > 4 else "")
                warnings.append(f"Не удалось проверить зависимости для {len(missing_version_meta)} мод(ов): {names}.")

            result = {
                "instance_id": instance_id,
                "checked": len(enabled_mods),
                "updates": updates,
                "missing_dependencies": missing_dependencies,
                "warnings": warnings,
                "checked_at": now_ts(),
            }
            self.tasks.update(tid, progress=0.96, message="Проверка завершена")
            self.tasks.finish(tid, result=result)
            return result

    @staticmethod
    def _update_entry(item: dict[str, Any], version: dict[str, Any], current_meta: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "project_id": str(item.get("project_id") or ""),
            "title": item.get("title") or str(item.get("project_id") or "?"),
            "icon_url": item.get("icon_url") or "",
            "url": item.get("url") or f"https://modrinth.com/mod/{item.get('project_id')}",
            "version_id": str(version.get("version_id") or ""),
            "version_number": version.get("version_number") or "",
            "version_name": version.get("name") or "",
            "version_type": version.get("version_type") or "release",
            "filename": version.get("filename") or "",
            "size": int(version.get("size") or 0),
            "date_published": version.get("date_published") or "",
            "current_version_id": str(item.get("version_id") or ""),
            "current_version": item.get("version_number") or (current_meta or {}).get("version_number") or "",
            "current_version_type": (current_meta or {}).get("version_type") or "",
            "project_type": "mod",
        }

    def apply_updates_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        instance_id = str(payload.get("instance_id") or "")
        inst = self.store.get_instance(instance_id)
        return self.submit("updates", f"Обновление выбранного: {inst['name']}", lambda tid: self._apply_updates(tid, payload))

    def _apply_updates(self, tid: str, payload: dict[str, Any]) -> dict[str, Any]:
        instance_id = str(payload.get("instance_id") or "")
        updates = [x for x in (payload.get("updates") or []) if isinstance(x, dict)]
        dependencies = [x for x in (payload.get("dependencies") or []) if isinstance(x, dict)]
        if not updates and not dependencies:
            raise RuntimeError("Не выбрано ни одного действия")
        with self._busy_instance(instance_id):
            with self.store.lock_for(instance_id):
                inst = self.store.get_instance(instance_id)
                loader = str(inst.get("loader") or "vanilla")
                game = self.store.ensure_game_dirs(instance_id)
                installed: list[dict[str, Any]] = []
                enabled: list[dict[str, Any]] = []
                warnings: list[str] = []
                optional: list[dict[str, Any]] = []
                errors: list[str] = []
                visited: set[str] = set()
                self.tasks.update(tid, progress=0.02, message="Подготовка выбранных изменений…")

                for dep in dependencies:
                    self.tasks.check_cancelled(tid)
                    pid = str(dep.get("project_id") or "")
                    if not pid:
                        continue
                    title = str(dep.get("title") or pid)
                    state = str(dep.get("state") or "missing")
                    if state == "disabled":
                        registry = self.store.load_registry(instance_id)
                        reg = (registry.get("items") or {}).get(self.store.registry_key("modrinth", pid))
                        if not reg or reg.get("kind") != "mods" or not reg.get("filename"):
                            errors.append(f"«{title}»: отключённый файл зависимости не найден")
                            continue
                        folder = game / "mods"
                        base = safe_filename(str(reg["filename"]))
                        actual, is_enabled = self._find_actual(folder, base)
                        if actual is None:
                            errors.append(f"«{title}»: файл зависимости не найден")
                            continue
                        if not is_enabled:
                            target = folder / base
                            renamed = False
                            for attempt in range(5):
                                try:
                                    actual.rename(target)
                                    renamed = True
                                    break
                                except PermissionError:
                                    if attempt == 4:
                                        errors.append(f"«{title}»: файл открыт другой программой и не может быть включён")
                                    else:
                                        time.sleep(0.1 * (attempt + 1))
                            if not renamed:
                                continue
                        enabled.append({"project_id": pid, "title": reg.get("title") or title, "filename": base})
                        continue
                    meta = {
                        "title": title,
                        "slug": dep.get("slug") or "",
                        "icon_url": dep.get("icon_url") or "",
                        "author": "",
                        "url": dep.get("url") or f"https://modrinth.com/mod/{pid}",
                        "project_type": "mod",
                    }
                    try:
                        self._install_mr_recursive(
                            tid, instance_id, inst, pid, "mod", dep.get("version_id") or None,
                            visited, installed, warnings, optional, True, meta,
                        )
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"«{title}»: {_friendly_error(exc)}")

                registry = self.store.load_registry(instance_id)
                registry_items = registry.get("items") or {}
                for up in updates:
                    self.tasks.check_cancelled(tid)
                    pid = str(up.get("project_id") or "")
                    if not pid:
                        continue
                    title = str(up.get("title") or pid)
                    version_id = str(up.get("version_id") or "")
                    if not version_id:
                        errors.append(f"«{title}»: не указана версия обновления")
                        continue
                    reg = registry_items.get(self.store.registry_key("modrinth", pid)) or {}
                    meta = {
                        "title": title,
                        "slug": reg.get("slug") or "",
                        "icon_url": up.get("icon_url") or reg.get("icon_url") or "",
                        "author": reg.get("author") or "",
                        "url": up.get("url") or reg.get("url") or f"https://modrinth.com/mod/{pid}",
                        "project_type": "mod",
                    }
                    try:
                        self._install_mr_recursive(
                            tid, instance_id, inst, pid, "mod", version_id,
                            visited, installed, warnings, optional, bool(reg.get("auto")), meta,
                        )
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"«{title}»: {_friendly_error(exc)}")

                if self.is_running(instance_id):
                    warnings.append("Minecraft уже запущен — перезапустите игру, чтобы изменения применились.")
                self.store.update_size(instance_id)
                result = {
                    "instance_id": instance_id,
                    "installed": installed,
                    "enabled": enabled,
                    "warnings": warnings,
                    "errors": errors,
                    "optional": optional,
                }
                self.tasks.finish(tid, result=result)
                return result

    def set_content_enabled(self, instance_id: str, kind: str, filename: str, enabled: bool) -> dict[str, Any]:
        if kind not in ("mods", "resourcepacks", "shaderpacks"):
            raise ValueError("Неизвестный тип содержимого")
        with self.store.lock_for(instance_id):
            self.store.get_instance(instance_id)
            game = self.store.ensure_game_dirs(instance_id)
            folder = game / kind
            base = safe_filename(filename)
            actual, is_enabled = self._find_actual(folder, base)
            if actual is None:
                raise FileNotFoundError("Файл не найден — возможно, он уже удалён")
            if is_enabled == enabled:
                return self.get_content(instance_id)
            target = folder / (base if enabled else base + ".disabled")
            for attempt in range(5):
                try:
                    actual.rename(target)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise RuntimeError("Не удалось переименовать файл: возможно, он открыт или игра ещё использует его")
                    time.sleep(0.1 * (attempt + 1))
            return self.get_content(instance_id)

    def delete_content(self, instance_id: str, kind: str, filename: str) -> dict[str, Any]:
        if kind not in ("mods", "resourcepacks", "shaderpacks"):
            raise ValueError("Неизвестный тип содержимого")
        with self.store.lock_for(instance_id):
            self.store.get_instance(instance_id)
            game = self.store.ensure_game_dirs(instance_id)
            folder = game / kind
            base = safe_filename(filename)
            actual, _enabled = self._find_actual(folder, base)
            if actual is not None:
                if actual.is_dir():
                    shutil.rmtree(actual)
                else:
                    try:
                        actual.unlink()
                    except PermissionError:
                        raise RuntimeError("Файл используется игрой или другой программой и не может быть удалён")
            registry = self.store.load_registry(instance_id)
            items = registry.get("items") or {}
            for k in [k for k, v in items.items() if v.get("kind") == kind and str(v.get("filename") or "").lower() == base.lower()]:
                items.pop(k, None)
            registry["items"] = items
            self.store.save_registry(instance_id, registry)
            self.store.update_size(instance_id)
            return self.get_content(instance_id)

    def uninstall_project(self, instance_id: str, source: str, project_id: str) -> dict[str, Any]:
        with self.store.lock_for(instance_id):
            registry = self.store.load_registry(instance_id)
            key = self.store.registry_key(source, str(project_id))
            items = registry.get("items") or {}
            reg = items.get(key)
            if reg:
                kind = reg.get("kind")
                filename = reg.get("filename")
                if kind in ("mods", "resourcepacks", "shaderpacks") and filename:
                    game = self.store.ensure_game_dirs(instance_id)
                    actual, _ = self._find_actual(game / kind, safe_filename(filename))
                    if actual is not None:
                        if actual.is_dir():
                            shutil.rmtree(actual)
                        else:
                            actual.unlink()
                items.pop(key, None)
                registry["items"] = items
                self.store.save_registry(instance_id, registry)
                self.store.update_size(instance_id)
            return self.get_content(instance_id)

    # ------------------------------------------------------------------ installing catalog projects
    def install_project_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = payload.get("title") or "Установка из каталога"
        instance_id = str(payload.get("instance_id") or "")
        return self.submit("catalog", f"Установка: {title}", lambda tid: self._install_project(tid, payload), queue_key=instance_id)

    def install_modpack_task(self, project_id: str, version_id: str = "") -> dict[str, Any]:
        return self.submit("modpack", "Установка сборки", lambda tid: self._install_modpack(tid, str(project_id), str(version_id or "")), queue_key="modpack")

    @staticmethod
    def _safe_rel_path(base: Path, rel: str) -> Path:
        raw = str(rel or "").replace("\\", "/")
        parts: list[str] = []
        for part in raw.split("/"):
            if not part or part == ".":
                continue
            if part == "..":
                raise ValueError("Путь выходит за пределы папки инстанса")
            parts.append(safe_filename(part))
        if not parts:
            raise ValueError("Некорректный путь файла в сборке")
        base_res = base.resolve()
        target = base_res.joinpath(*parts).resolve()
        if target != base_res and base_res not in target.parents:
            raise ValueError("Путь выходит за пределы папки инстанса")
        return target

    def _download_modpack_file(
        self,
        tid: str,
        url: str,
        target: Path,
        expected_size: int | None,
        expected_sha1: str | None,
        label: str,
        progress_base: float,
        progress_span: float,
        message_prefix: str = "Скачивание",
    ) -> Path:
        self.tasks.check_cancelled(tid)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass
        headers = {"User-Agent": USER_AGENT}
        sha = hashlib.sha1()
        done = 0
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(10, 120), allow_redirects=True) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or expected_size or 0)
                with open(part, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=256 * 1024):
                        self.tasks.check_cancelled(tid)
                        if not chunk:
                            continue
                        f.write(chunk)
                        sha.update(chunk)
                        done += len(chunk)
                        if total:
                            frac = min(1.0, done / total)
                            self.tasks.update(
                                tid,
                                progress=progress_base + progress_span * frac,
                                message=f"{message_prefix}: {label} — {int(frac * 100)}%",
                            )
            if expected_sha1 and sha.hexdigest().lower() != str(expected_sha1).lower():
                raise RuntimeError(f"Файл {target.name} повреждён при загрузке (не совпала контрольная сумма).")
            os.replace(part, target)
            return target
        finally:
            try:
                if part.exists():
                    part.unlink()
            except OSError:
                pass

    def _install_modpack(self, tid: str, project_id: str, version_id: str = "") -> dict[str, Any]:
        self.tasks.check_cancelled(tid)
        project = self.catalog._mr_get(f"/project/{project_id}", ttl=1200)
        if not isinstance(project, dict):
            raise RuntimeError("Не удалось получить информацию о сборке")
        if version_id:
            version = self.catalog.mr_version_by_id(version_id, "modpack")
        else:
            versions = self.catalog.mr_versions(project_id, "", "", "modpack")
            if not versions:
                raise RuntimeError("У сборки нет доступных версий")
            version = versions[0]
        url = str(version.get("url") or "")
        filename = str(version.get("filename") or "")
        if not url or not filename:
            raise RuntimeError("У выбранной версии сборки нет файла .mrpack")
        pack_title = str(project.get("title") or project_id)
        cache_dir = self.store.cache_dir / "modpacks"
        cache_dir.mkdir(parents=True, exist_ok=True)
        pack_name = safe_filename(filename if filename.lower().endswith(".mrpack") else filename + ".mrpack")
        pack_path = cache_dir / pack_name
        hashes = version.get("hashes") or {}
        self.tasks.update(tid, progress=0.02, message=f"Скачивание сборки «{pack_title}»…")
        self._download_modpack_file(
            tid, url, pack_path, int(version.get("size") or 0), str(hashes.get("sha1") or ""),
            pack_name, 0.02, 0.20, "Скачивание сборки",
        )
        try:
            with zipfile.ZipFile(pack_path) as zf:
                try:
                    manifest = json.loads(zf.read("modrinth.index.json").decode("utf-8"))
                except KeyError as exc:
                    raise RuntimeError("В архиве сборки нет modrinth.index.json") from exc
                except Exception as exc:
                    raise RuntimeError("Не удалось прочитать описание сборки (.mrpack)") from exc
                if not isinstance(manifest, dict):
                    raise RuntimeError("Некорректное описание сборки")
                deps = manifest.get("dependencies") or {}
                mc_version = str(deps.get("minecraft") or "").strip()
                if not mc_version:
                    gv = version.get("game_versions") or []
                    mc_version = str(gv[0]) if gv else ""
                if not mc_version:
                    raise RuntimeError("В сборке не указана версия Minecraft")
                loader = "vanilla"
                loader_version = ""
                for dep_key, loader_id in (("neoforge", "neoforge"), ("forge", "forge"), ("fabric-loader", "fabric"), ("quilt-loader", "quilt")):
                    if deps.get(dep_key):
                        loader = loader_id
                        loader_version = str(deps.get(dep_key) or "").strip()
                        break
                if loader == "vanilla":
                    for candidate in (version.get("loaders") or []):
                        if candidate in ("fabric", "forge", "neoforge", "quilt"):
                            loader = candidate
                            break
                raw_name = str(manifest.get("name") or pack_title or "Сборка").strip()
                inst_name = raw_name[:48] or "Сборка"
                pack_avatar = _image_data_url(str(project.get("icon_url") or ""))
                inst = self.store.create_instance({
                    "name": inst_name,
                    "mc_version": mc_version,
                    "loader": loader,
                    "loader_version": loader_version,
                    "avatar": pack_avatar,
                })
                instance_id = inst["id"]
                game = self.store.ensure_game_dirs(instance_id)
                try:
                    files = [f for f in (manifest.get("files") or []) if isinstance(f, dict)]
                    allowed_files = []
                    for entry in files:
                        env = entry.get("env") or {}
                        if str(env.get("client") or "required").lower() == "unsupported":
                            continue
                        allowed_files.append(entry)
                    total_bytes = sum(int(e.get("fileSize") or 0) for e in allowed_files) or max(1, len(allowed_files) * 1_000_000)
                    done_bytes = 0
                    self.tasks.update(tid, progress=0.24, message=f"Установка файлов сборки: 0/{len(allowed_files)}")
                    self.tasks.log(tid, f"Сборка «{pack_title}»: файлов {len(allowed_files)}, Minecraft {mc_version}, загрузчик {loader} {loader_version}".strip())
                    for idx, entry in enumerate(allowed_files, 1):
                        self.tasks.check_cancelled(tid)
                        rel = str(entry.get("path") or "").strip()
                        downloads = entry.get("downloads") or []
                        file_url = str(downloads[0]) if downloads else ""
                        if not rel or not file_url:
                            continue
                        target = self._safe_rel_path(game, rel)
                        file_hashes = entry.get("hashes") or {}
                        file_size = int(entry.get("fileSize") or 0)
                        base = 0.24 + 0.68 * (done_bytes / total_bytes)
                        span = max(0.001, 0.68 * ((file_size or (total_bytes / max(1, len(allowed_files)))) / total_bytes))
                        self.tasks.update(tid, message=f"Установка файлов сборки: {idx}/{len(allowed_files)} — {target.name}")
                        self._download_modpack_file(
                            tid, file_url, target, file_size, str(file_hashes.get("sha1") or ""),
                            target.name, base, span, "Загрузка файлов",
                        )
                        done_bytes += file_size or int(total_bytes / max(1, len(allowed_files)))
                    self.tasks.update(tid, progress=0.94, message="Распаковка дополнений сборки…")
                    for prefix in ("overrides/", "client-overrides/"):
                        for info in zf.infolist():
                            name = info.filename.replace("\\", "/")
                            if not name.startswith(prefix) or name.endswith("/"):
                                continue
                            rel = name[len(prefix):]
                            if not rel:
                                continue
                            target = self._safe_rel_path(game, rel)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with zf.open(info) as src, open(target, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                    rec = self.store.get_instance(instance_id)
                    rec["modpack"] = {
                        "source": "modrinth",
                        "project_id": str(project_id),
                        "title": pack_title,
                        "version_id": str(version.get("version_id") or ""),
                        "version_number": str(version.get("version_number") or ""),
                        "icon_url": str(project.get("icon_url") or ""),
                    }
                    self.store.save_instance(rec)
                    self.store.update_size(instance_id)
                    self.store.set_active(instance_id)
                    self.tasks.update(tid, progress=1.0, message=f"Сборка «{inst_name}» установлена")
                    return {"instance_id": instance_id, "name": inst_name, "files": len(allowed_files)}
                except Exception:
                    try:
                        self.store.delete_instance(instance_id)
                    except Exception:
                        pass
                    raise
        except zipfile.BadZipFile as exc:
            raise RuntimeError("Скачанный файл сборки повреждён (не ZIP/.mrpack)") from exc

    def _download_file(self, tid: str, url: str, dest_dir: Path, filename: str, expected_size: int | None, expected_sha1: str | None, label: str) -> Path:
        self.tasks.check_cancelled(tid)
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = safe_filename(filename)
        target = safe_join(dest_dir, name)
        # Если этот файл был отключён — включаем (удаляем старую .disabled-версию)
        disabled = target.with_name(target.name + ".disabled")
        part = target.with_name(target.name + ".part")
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass
        headers = {"User-Agent": USER_AGENT}
        self.tasks.update(tid, message=f"Скачивание: {label}")
        self.tasks.log(tid, f"Скачивание {name}")
        sha = hashlib.sha1()
        done = 0
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(10, 120), allow_redirects=True) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or expected_size or 0)
                with open(part, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=256 * 1024):
                        self.tasks.check_cancelled(tid)
                        if not chunk:
                            continue
                        f.write(chunk)
                        sha.update(chunk)
                        done += len(chunk)
                        if total:
                            self._bump(tid, 0.15 + 0.75 * (done / total))
                            self.tasks.update(tid, message=f"Скачивание: {label} — {int(done * 100 / total)}%")
            if expected_sha1 and sha.hexdigest().lower() != str(expected_sha1).lower():
                raise RuntimeError(f"Файл {name} повреждён при загрузке (не совпала контрольная сумма). Попробуйте ещё раз.")
            if disabled.exists() and disabled.is_file():
                try:
                    disabled.unlink()
                except OSError:
                    pass
            os.replace(part, target)
            return target
        finally:
            try:
                if part.exists():
                    part.unlink()
            except OSError:
                pass

    def _record_content(self, instance_id: str, *, source: str, project_id: str, filename: str, kind: str, project_type: str, version: dict[str, Any], meta: dict[str, Any], auto: bool) -> None:
        registry = self.store.load_registry(instance_id)
        key = self.store.registry_key(source, str(project_id))
        items = registry.setdefault("items", {})
        old = items.get(key)
        if old and old.get("filename") and old.get("filename") != filename:
            old_kind = old.get("kind") if old.get("kind") in ("mods", "resourcepacks", "shaderpacks") else kind
            try:
                game = self.store.ensure_game_dirs(instance_id)
                actual, _enabled = self._find_actual(game / old_kind, safe_filename(old["filename"]))
                if actual is not None:
                    if actual.is_dir():
                        shutil.rmtree(actual)
                    else:
                        actual.unlink()
            except Exception:
                pass
        items[key] = {
            "source": source,
            "project_id": str(project_id),
            "slug": meta.get("slug") or "",
            "title": meta.get("title") or project_id,
            "icon_url": meta.get("icon_url") or "",
            "author": meta.get("author") or "",
            "url": meta.get("url") or "",
            "kind": kind,
            "project_type": project_type,
            "filename": filename,
            "version_id": str(version.get("version_id") or ""),
            "version_number": version.get("version_number") or "",
            "version_name": version.get("name") or "",
            "installed_at": now_ts(),
            "auto": bool(auto),
            "categories": [str(c) for c in (meta.get("categories") or [])][:10],
        }
        self.store.save_registry(instance_id, registry)

    def _light_meta(self, source: str, project_id: str, ptype: str) -> dict[str, Any]:
        if source == "modrinth":
            info = self.catalog._mr_project_light(str(project_id))
            return {
                "title": info.get("title") or str(project_id),
                "slug": info.get("slug") or "",
                "icon_url": info.get("icon_url") or "",
                "author": "",
                "url": f"https://modrinth.com/{info.get('project_type') or ptype}/{info.get('slug') or project_id}",
                "project_type": info.get("project_type") or ptype,
            }
        try:
            info = self.catalog._cf_mod_info(str(project_id))
            return {
                "title": info.get("title") or str(project_id),
                "slug": info.get("slug") or "",
                "icon_url": info.get("icon_url") or "",
                "author": (info.get("authors") or [""])[0],
                "url": f"https://www.curseforge.com/minecraft/{self.catalog._cf_url_segment(ptype)}/{info.get('slug') or project_id}",
                "project_type": ptype,
            }
        except Exception:
            return {"title": str(project_id), "slug": "", "icon_url": "", "author": "", "url": "", "project_type": ptype}

    def _install_mr_recursive(
        self,
        tid: str,
        instance_id: str,
        inst: dict[str, Any],
        project_id: str,
        ptype: str,
        version_id: str | None,
        visited: set[str],
        installed: list[dict[str, Any]],
        warnings: list[str],
        optional: list[dict[str, Any]],
        auto: bool,
        meta: dict[str, Any] | None,
        depth: int = 0,
    ) -> dict[str, Any] | None:
        self.tasks.check_cancelled(tid)
        if depth > 12:
            raise RuntimeError("Слишком глубокая цепочка зависимостей — установка остановлена")
        pid = str(project_id)
        key = f"modrinth:{pid}"
        if depth > 0:
            registry = self.store.load_registry(instance_id)
            existing = (registry.get("items") or {}).get(key)
            if existing and existing.get("kind") in ("mods", "resourcepacks", "shaderpacks") and existing.get("filename"):
                actual, is_enabled = self._find_actual(self.store.ensure_game_dirs(instance_id) / existing["kind"], safe_filename(existing["filename"]))
                if actual is not None and is_enabled:
                    return None
        if key in visited:
            return None
        visited.add(key)
        mc = inst["mc_version"]
        loader = inst["loader"]
        if ptype == "mod" and loader == "vanilla":
            raise CatalogError("Мод требует загрузчик (Fabric, Forge, NeoForge или Quilt), а инстанс создан без него.")
        if ptype == "shader" and loader not in ("fabric", "quilt", "neoforge", "forge"):
            raise CatalogError("Шейдеры не работают в vanilla-инстансе. Создайте инстанс Fabric или NeoForge — Iris установится автоматически.")

        ver: dict[str, Any] | None = None
        if version_id:
            try:
                candidate = self.catalog.mr_version_by_id(str(version_id), ptype)
                compatible = (not mc or mc in (candidate.get("game_versions") or []))
                if ptype == "mod":
                    lset = {x.lower() for x in candidate.get("loaders") or []}
                    allowed = {"fabric", "quilt"} if loader == "quilt" else {loader}
                    compatible = compatible and bool(lset & allowed)
                if compatible:
                    ver = candidate
            except CatalogError:
                ver = None
        if ver is None:
            versions = self.catalog.mr_versions(pid, mc, loader, ptype)
            if not versions:
                name = (meta or {}).get("title") or (self._light_meta("modrinth", pid, ptype).get("title") if not meta else "") or pid
                raise CatalogError(f"Нет совместимой версии для «{name}» (Minecraft {mc}, {loader}).")
            ver = versions[0]

        project_meta = meta or self._light_meta("modrinth", pid, ptype)
        deps = ver.get("dependencies") or []

        # Сначала обязательные зависимости, затем сам файл
        for d in deps:
            if d.get("type") != "required" or not d.get("project_id"):
                continue
            dep_id = str(d["project_id"])
            if dep_id == pid:
                continue
            self._install_mr_recursive(
                tid, instance_id, inst, dep_id, "mod", d.get("version_id"), visited, installed, warnings, optional, True, None, depth + 1
            )
        for d in deps:
            if d.get("type") == "optional" and d.get("project_id"):
                optional.append({"source": "modrinth", "project_id": str(d["project_id"]), "title": self._dep_title("modrinth", str(d["project_id"]), d.get("title")), "type": "optional"})

        kind = KINDS.get(ptype, "mods")
        game = self.store.ensure_game_dirs(instance_id)
        filename = ver.get("filename") or ""
        hashes = ver.get("hashes") or {}
        if not ver.get("url") or not filename:
            raise CatalogError("У выбранной версии нет доступного файла для скачивания")
        self._download_file(tid, ver["url"], game / kind, filename, int(ver.get("size") or 0), hashes.get("sha1"), project_meta.get("title") or filename)
        self._record_content(
            instance_id,
            source="modrinth",
            project_id=pid,
            filename=safe_filename(filename),
            kind=kind,
            project_type=ptype,
            version=ver,
            meta=project_meta,
            auto=auto,
        )
        installed.append(
            {
                "source": "modrinth",
                "project_id": pid,
                "title": project_meta.get("title") or pid,
                "filename": filename,
                "kind": kind,
                "project_type": ptype,
                "version_number": ver.get("version_number") or "",
                "auto": bool(auto),
                "icon_url": project_meta.get("icon_url") or "",
            }
        )
        return ver

    def _install_cf_recursive(
        self,
        tid: str,
        instance_id: str,
        inst: dict[str, Any],
        mod_id: str,
        ptype: str,
        file_id: str | None,
        visited: set[str],
        installed: list[dict[str, Any]],
        warnings: list[str],
        optional: list[dict[str, Any]],
        auto: bool,
        meta: dict[str, Any] | None,
        depth: int = 0,
    ) -> dict[str, Any] | None:
        self.tasks.check_cancelled(tid)
        if depth > 12:
            raise RuntimeError("Слишком глубокая цепочка зависимостей — установка остановлена")
        mid = str(mod_id)
        key = f"curseforge:{mid}"
        if key in visited:
            return None
        visited.add(key)
        mc = inst["mc_version"]
        loader = inst["loader"]
        if ptype == "mod" and loader not in ("fabric", "forge", "neoforge", "quilt"):
            raise CatalogError("Мод требует загрузчик (Fabric, Forge, NeoForge или Quilt), а инстанс создан без него.")
        if ptype == "shader" and loader not in ("fabric", "quilt", "neoforge", "forge"):
            raise CatalogError("Шейдеры не работают в vanilla-инстансе. Создайте инстанс Fabric или NeoForge — Iris установится автоматически.")

        ver: dict[str, Any] | None = None
        if file_id:
            try:
                candidate = self.catalog.cf_file_by_id(mid, str(file_id), ptype)
                if (not mc or mc in (candidate.get("game_versions") or [])) and (ptype != "mod" or loader in (candidate.get("loaders") or []) or (loader == "quilt" and "fabric" in (candidate.get("loaders") or []))):
                    ver = candidate
            except CatalogError:
                ver = None
        if ver is None:
            files = self.catalog.cf_files_for(mid, mc, loader, ptype)
            if not files:
                info = meta or self._light_meta("curseforge", mid, ptype)
                raise CatalogError(f"Нет совместимого файла для «{info.get('title') or mid}» (Minecraft {mc}, {loader}). Возможно, автор запретил загрузку через API.")
            ver = files[0]

        project_meta = meta or self._light_meta("curseforge", mid, ptype)
        deps = ver.get("dependencies") or []
        for d in deps:
            if d.get("type") != "required" or not d.get("project_id"):
                continue
            dep_id = str(d["project_id"])
            if dep_id == mid:
                continue
            self._install_cf_recursive(tid, instance_id, inst, dep_id, "mod", None, visited, installed, warnings, optional, True, None, depth + 1)
        for d in deps:
            if d.get("type") == "optional" and d.get("project_id"):
                optional.append({"source": "curseforge", "project_id": str(d["project_id"]), "title": self._dep_title("curseforge", str(d["project_id"]), d.get("title")), "type": "optional"})

        kind = KINDS.get(ptype, "mods")
        game = self.store.ensure_game_dirs(instance_id)
        filename = ver.get("filename") or ""
        if not ver.get("url") or not filename:
            raise CatalogError("Файл недоступен для скачивания")
        self._download_file(tid, ver["url"], game / kind, filename, int(ver.get("size") or 0), (ver.get("hashes") or {}).get("sha1"), project_meta.get("title") or filename)
        self._record_content(
            instance_id,
            source="curseforge",
            project_id=mid,
            filename=safe_filename(filename),
            kind=kind,
            project_type=ptype,
            version=ver,
            meta=project_meta,
            auto=auto,
        )
        installed.append(
            {
                "source": "curseforge",
                "project_id": mid,
                "title": project_meta.get("title") or mid,
                "filename": filename,
                "kind": kind,
                "project_type": ptype,
                "version_number": ver.get("version_number") or "",
                "auto": bool(auto),
                "icon_url": project_meta.get("icon_url") or "",
            }
        )
        return ver

    def _install_project(self, tid: str, payload: dict[str, Any]) -> dict[str, Any]:
        instance_id = str(payload.get("instance_id") or "")
        source = str(payload.get("source") or "modrinth").lower()
        project_id = str(payload.get("project_id") or "")
        if source not in ("modrinth", "curseforge"):
            raise RuntimeError("Неизвестный источник каталога")
        if not project_id:
            raise RuntimeError("Не указан проект")
        version_id = payload.get("version_id")
        version_id = str(version_id) if version_id else None
        ptype = str(payload.get("project_type") or "").strip().lower()
        if ptype not in PROJECT_TYPES:
            ptype = ""

        with self._busy_instance(instance_id, wait=True):
            with self.store.lock_for(instance_id):
                inst = self.store.get_instance(instance_id)
                loader = inst["loader"]
                if not ptype:
                    detail = self.catalog.detail(source, project_id, inst)
                    ptype = detail.get("project_type") or "mod"
                if ptype == "mod" and loader == "vanilla":
                    raise CatalogError("Моды требуют загрузчик. Выберите инстанс с Fabric, Forge, NeoForge или Quilt (или создайте новый).")
                if ptype == "shader" and loader not in ("fabric", "quilt", "neoforge", "forge"):
                    raise CatalogError("Шейдеры не работают в vanilla-инстансе. Создайте инстанс Fabric или NeoForge — Iris установится автоматически.")

                installed: list[dict[str, Any]] = []
                warnings: list[str] = []
                optional: list[dict[str, Any]] = []
                visited: set[str] = set()
                self.tasks.update(tid, progress=0.04, message="Поиск совместимой версии…")

                meta = {
                    "title": payload.get("title") or project_id,
                    "slug": payload.get("slug") or "",
                    "icon_url": payload.get("icon_url") or "",
                    "author": payload.get("author") or "",
                    "url": payload.get("url") or "",
                    "project_type": ptype,
                }

                # Шейдеры: автоматически ставим Iris (и его зависимости) в поддерживаемых загрузчиках
                if ptype == "shader":
                    if loader in ("fabric", "quilt", "neoforge") and not (source == "modrinth" and project_id == IRIS_PROJECT_ID):
                        iris_meta = {"title": "Iris Shaders", "slug": "iris", "icon_url": "", "author": "IrisShaders", "url": "https://modrinth.com/mod/iris", "project_type": "mod"}
                        try:
                            self._install_mr_recursive(tid, instance_id, inst, IRIS_PROJECT_ID, "mod", None, visited, installed, warnings, optional, True, iris_meta)
                        except Exception as exc:  # noqa: BLE001
                            warnings.append(f"Iris не установлен автоматически: {_friendly_error(exc)}. Шейдер появится в папке, но может не работать.")
                    elif loader == "forge":
                        warnings.append("Для шейдеров на Forge нужен Oculus или OptiFine — установите их отдельно.")

                if source == "modrinth":
                    self._install_mr_recursive(tid, instance_id, inst, project_id, ptype, version_id, visited, installed, warnings, optional, False, meta)
                else:
                    self._install_cf_recursive(tid, instance_id, inst, project_id, ptype, version_id, visited, installed, warnings, optional, False, meta)

                if self.is_running(instance_id):
                    warnings.append("Minecraft уже запущен — перезапустите игру, чтобы новый контент применился.")

                # Уникальные необязательные зависимости
                seen_opt: set[str] = set()
                opt_unique: list[dict[str, Any]] = []
                for o in optional:
                    k = f"{o.get('source')}:{o.get('project_id')}"
                    if k not in seen_opt:
                        seen_opt.add(k)
                        opt_unique.append(o)

                self.store.update_size(instance_id)
                self.tasks.log(tid, "Установлено: " + ", ".join(x["title"] for x in installed))
                return {"instance_id": instance_id, "installed": installed, "warnings": warnings, "optional": opt_unique}
