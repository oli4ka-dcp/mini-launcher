"""Серверы Minecraft: несколько серверов, контент, RCON-консоль и администрирование."""
from __future__ import annotations

import ctypes
import functools
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .java_env import ensure_java, required_java_major, system_info
from .store import Store
from .util import clamp, load_json, now_ts, safe_filename, save_json

CREATE_NO_WINDOW = 0x08000000
STARTF_USESHOWWINDOW = 0x00000001
USER_AGENT = "MiniLauncher/1.9 (+local Minecraft server manager)"
MODRINTH_API = "https://api.modrinth.com/v2"
PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")


def _hidden_startupinfo() -> subprocess.STARTUPINFO:
    si = subprocess.STARTUPINFO()
    si.dwFlags |= STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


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


def _local_addresses() -> list[dict[str, Any]]:
    ips: list[str] = []
    try:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = entry[4][0]
            if ip and not ip.startswith("127.") and ip != "0.0.0.0" and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    def rank(ip: str) -> tuple[int, str]:
        if ip.startswith("26."):
            return (0, ip)
        if ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172."):
            return (1, ip)
        return (2, ip)

    ips.sort(key=rank)
    return [{"ip": ip, "radmin": ip.startswith("26."), "label": "Radmin VPN" if ip.startswith("26.") else "Локальная сеть"} for ip in ips]


def _preferred_host() -> str:
    addrs = _local_addresses()
    return addrs[0]["ip"] if addrs else "127.0.0.1"


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _encode_prop(value: Any) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ")
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif 32 <= code < 127:
            out.append(ch)
        else:
            out.append(f"\\u{code:04x}")
    return "".join(out)


def _decode_prop(value: str) -> str:
    def repl(m: re.Match) -> str:
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            return m.group(0)
    return re.sub(r"\\u([0-9a-fA-F]{4})", repl, value or "").replace("\\\\", "\\")


def _read_properties(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        raw = line.strip()
        if not raw or raw.startswith("#") or raw.startswith("!") or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        out[key.strip()] = _decode_prop(value.strip())
    return out


def _set_properties(path: Path, updates: dict[str, str]) -> None:
    lines: list[str] = []
    if path.is_file():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
    seen: set[str] = set()
    new_lines: list[str] = []
    wanted = {k: _encode_prop(v) for k, v in updates.items()}
    for line in lines:
        raw = line.strip()
        if raw and not raw.startswith("#") and "=" in raw:
            key = raw.split("=", 1)[0].strip()
            if key in wanted:
                if key in seen:
                    continue
                new_lines.append(f"{key}={wanted[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    for key, value in wanted.items():
        if key not in seen:
            new_lines.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _find_free_port(start: int) -> int:
    port = max(1024, min(65000, int(start)))
    for _ in range(500):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("0.0.0.0", port))
            return port
        except OSError:
            port += 1
        finally:
            try:
                sock.close()
            except OSError:
                pass
    raise RuntimeError("Не удалось подобрать свободный порт")


def _port_free(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("0.0.0.0", int(port)))
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _rcon_command(port: int, password: str, command: str, timeout: float = 6.0, ignore_close: bool = False) -> str:
    def recv_exact(sock: socket.socket, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("RCON-соединение закрыто")
            data += chunk
        return data

    def send_packet(sock: socket.socket, rid: int, ptype: int, payload: str) -> None:
        body = struct.pack("<ii", rid, ptype) + payload.encode("utf-8") + b"\x00\x00"
        sock.sendall(struct.pack("<i", len(body)) + body)

    def read_packet(sock: socket.socket) -> tuple[int, int, str]:
        length = struct.unpack("<i", recv_exact(sock, 4))[0]
        if length < 10 or length > 4 * 1024 * 1024:
            raise RuntimeError("Некорректный ответ RCON")
        body = recv_exact(sock, length)
        rid, ptype = struct.unpack("<ii", body[:8])
        text = body[8:-2].decode("utf-8", errors="replace") if len(body) > 10 else ""
        return rid, ptype, text

    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout) as sock:
            sock.settimeout(timeout)
            send_packet(sock, 1, 3, password)
            rid, ptype, text = read_packet(sock)
            if rid == -1:
                raise RuntimeError("Неверный пароль RCON")
            if ptype == 0 and rid != 1:
                raise RuntimeError("Сервер отклонил RCON-подключение")
            send_packet(sock, 2, 2, command)
            try:
                rid2, ptype2, text = read_packet(sock)
            except Exception:
                if ignore_close:
                    return ""
                raise
            chunks = [text]
            sock.settimeout(0.12)
            while True:
                try:
                    _, _, more = read_packet(sock)
                    if more:
                        chunks.append(more)
                except Exception:
                    break
            return "".join(chunks).strip()
    except Exception:
        if ignore_close:
            return ""
        raise


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        pass


class ServerService:
    def __init__(self, store: Store, tasks: Any, mc: Any):
        self.store = store
        self.tasks = tasks
        self.mc = mc
        self.servers_dir = store.data_dir / "servers"
        self.servers_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._active: dict[str, dict[str, Any]] = {}
        self._busy: set[str] = set()
        self._http: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ paths / config
    def _root(self, server_id: str) -> Path:
        if not server_id or any(c in server_id for c in "/\\..") or len(server_id) > 40:
            raise KeyError("Сервер не найден")
        root = self.servers_dir / server_id
        if not (root / "server.json").is_file():
            raise KeyError("Сервер не найден")
        return root

    def _game_dir(self, server_id: str) -> Path:
        root = self._root(server_id) / "server"
        root.mkdir(parents=True, exist_ok=True)
        (root / "mods").mkdir(parents=True, exist_ok=True)
        (root / "resourcepacks").mkdir(parents=True, exist_ok=True)
        return root

    def _read_cfg(self, server_id: str) -> dict[str, Any]:
        cfg = load_json(self._root(server_id) / "server.json", {})
        if not isinstance(cfg, dict):
            raise KeyError("Сервер не найден")
        cfg.setdefault("id", server_id)
        cfg.setdefault("name", "Сервер")
        cfg.setdefault("mc_version", "1.21.1")
        cfg.setdefault("loader", "vanilla")
        cfg.setdefault("loader_version", "")
        cfg.setdefault("port", 25565)
        cfg.setdefault("memory_mb", 2048)
        cfg.setdefault("eula_accepted", False)
        cfg.setdefault("prepared_key", "")
        cfg.setdefault("prepared_at", 0)
        cfg.setdefault("jar_name", "")
        cfg.setdefault("jar_sha1", "")
        cfg.setdefault("rcon_port", 0)
        cfg.setdefault("rcon_password", "")
        cfg.setdefault("created_at", now_ts())
        return cfg

    def _save_cfg(self, server_id: str, cfg: dict[str, Any]) -> None:
        cfg["updated_at"] = now_ts()
        with self._lock:
            save_json(self._root(server_id) / "server.json", cfg)

    def _content_path(self, server_id: str) -> Path:
        return self._root(server_id) / "content.json"

    def _read_content(self, server_id: str) -> dict[str, Any]:
        raw = load_json(self._content_path(server_id), None)
        if not isinstance(raw, dict) or not isinstance(raw.get("items"), dict):
            return {"items": {}, "active_resourcepack": ""}
        raw.setdefault("active_resourcepack", "")
        return raw

    def _save_content(self, server_id: str, data: dict[str, Any]) -> None:
        with self._lock:
            save_json(self._content_path(server_id), data)

    def _log_path(self, server_id: str) -> Path:
        return self.store.logs_dir / f"server-{server_id}.log"

    def _state_path(self, server_id: str) -> Path:
        return self._root(server_id) / "server-state.json"

    @staticmethod
    def _kind_for(cfg: dict[str, Any]) -> str:
        return "fabric" if str(cfg.get("loader") or "").lower() == "fabric" else "vanilla"

    @staticmethod
    def _jar_name(kind: str) -> str:
        return "fabric-server-launch.jar" if kind == "fabric" else "server.jar"

    @staticmethod
    def _prepared_key(cfg: dict[str, Any], kind: str) -> str:
        return f"{cfg.get('mc_version') or ''}|{kind}|{cfg.get('loader_version') or ''}"

    def _is_prepared(self, server_id: str, cfg: dict[str, Any]) -> bool:
        kind = self._kind_for(cfg)
        jar = self._game_dir(server_id) / self._jar_name(kind)
        return jar.is_file() and jar.stat().st_size > 1000 and cfg.get("prepared_key") == self._prepared_key(cfg, kind)

    def _running_info(self, server_id: str) -> dict[str, Any] | None:
        with self._lock:
            cur = self._active.get(server_id)
            if cur:
                proc = cur.get("process")
                if proc is not None and proc.poll() is None:
                    return {"pid": cur["pid"], "started_at": cur["started_at"], "port": cur["port"]}
                self._active.pop(server_id, None)
        state = load_json(self._state_path(server_id), None)
        if isinstance(state, dict) and _pid_alive(int(state.get("pid") or 0)):
            return {"pid": int(state["pid"]), "started_at": float(state.get("started_at") or 0), "port": int(state.get("port") or 0)}
        return None

    # ------------------------------------------------------------------ CRUD
    def _next_port(self) -> int:
        used = set()
        for d in self.servers_dir.iterdir():
            if d.is_dir():
                cfg = load_json(d / "server.json", None)
                if isinstance(cfg, dict) and cfg.get("port"):
                    try:
                        used.add(int(cfg["port"]))
                    except (TypeError, ValueError):
                        pass
        port = 25565
        while port in used or not _port_free(port):
            port += 1
            if port > 65000:
                port = _find_free_port(25565)
                break
        return port

    def create_server(self, payload: dict[str, Any]) -> dict[str, Any]:
        payload = payload or {}
        name = str(payload.get("name") or "").strip()[:48]
        if not name:
            raise ValueError("Укажите название сервера")
        mc_version = str(payload.get("mc_version") or "").strip()
        if not mc_version:
            raise ValueError("Укажите версию Minecraft")
        loader = str(payload.get("loader") or "vanilla").strip().lower()
        if loader not in ("vanilla", "fabric"):
            raise ValueError("Первый выпуск поддерживает Vanilla и Fabric")
        try:
            port = int(payload.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        if not port:
            port = self._next_port()
        if not (1024 <= port <= 65535):
            raise ValueError("Порт должен быть от 1024 до 65535")
        if not _port_free(port):
            raise ValueError(f"Порт {port} уже занят")
        for d in self.servers_dir.iterdir():
            if d.is_dir():
                other = load_json(d / "server.json", None)
                if isinstance(other, dict) and int(other.get("port") or 0) == port:
                    raise ValueError(f"Порт {port} уже назначен серверу «{other.get('name')}»")
        try:
            memory = int(payload.get("memory_mb") or self.store.settings.get("default_memory_mb") or 2048)
        except (TypeError, ValueError):
            memory = 2048
        memory = clamp(memory, 512, 32768)
        sid = uuid.uuid4().hex[:10]
        root = self.servers_dir / sid
        while root.exists():
            sid = uuid.uuid4().hex[:10]
            root = self.servers_dir / sid
        (root / "server" / "mods").mkdir(parents=True, exist_ok=True)
        (root / "server" / "resourcepacks").mkdir(parents=True, exist_ok=True)
        ts = now_ts()
        cfg = {
            "id": sid,
            "name": name,
            "mc_version": mc_version,
            "loader": loader,
            "loader_version": str(payload.get("loader_version") or "").strip(),
            "port": port,
            "memory_mb": memory,
            "eula_accepted": False,
            "prepared_key": "",
            "prepared_at": 0,
            "jar_name": "",
            "jar_sha1": "",
            "rcon_port": 0,
            "rcon_password": "",
            "created_at": ts,
            "updated_at": ts,
        }
        save_json(root / "server.json", cfg)
        save_json(root / "content.json", {"items": {}, "active_resourcepack": ""})
        return self.overview(sid)

    def list_servers(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.servers_dir.is_dir():
            return out
        for d in self.servers_dir.iterdir():
            if d.is_dir() and (d / "server.json").is_file():
                try:
                    out.append(self.overview(d.name))
                except Exception:
                    pass
        out.sort(key=lambda x: -float(x.get("created_at") or 0))
        return out

    def update_server(self, server_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        patch = patch or {}
        if "name" in patch:
            name = str(patch.get("name") or "").strip()[:48]
            if not name:
                raise ValueError("Название сервера не может быть пустым")
            cfg["name"] = name
        if "port" in patch:
            try:
                port = int(patch.get("port"))
            except (TypeError, ValueError):
                raise ValueError("Порт должен быть числом от 1024 до 65535")
            if not (1024 <= port <= 65535):
                raise ValueError("Порт должен быть от 1024 до 65535")
            if port != int(cfg.get("port") or 0):
                if self._running_info(server_id):
                    raise ValueError("Остановите сервер перед сменой порта")
                if not _port_free(port):
                    raise ValueError(f"Порт {port} уже занят")
                for d in self.servers_dir.iterdir():
                    if d.is_dir() and d.name != server_id:
                        other = load_json(d / "server.json", None)
                        if isinstance(other, dict) and int(other.get("port") or 0) == port:
                            raise ValueError(f"Порт {port} уже назначен серверу «{other.get('name')}»")
                cfg["port"] = port
        if "memory_mb" in patch:
            try:
                memory = int(patch.get("memory_mb"))
            except (TypeError, ValueError):
                raise ValueError("Некорректный объём памяти")
            if not (512 <= memory <= 32768):
                raise ValueError("Память должна быть от 512 до 32768 МБ")
            cfg["memory_mb"] = memory
        if "eula_accepted" in patch:
            accepted = bool(patch.get("eula_accepted"))
            cfg["eula_accepted"] = accepted
            cfg["eula_accepted_at"] = now_ts() if accepted else 0
        self._save_cfg(server_id, cfg)
        return self.overview(server_id)

    def delete_server(self, server_id: str) -> dict[str, Any]:
        self._root(server_id)
        if self._running_info(server_id):
            self.stop_server(server_id)
        with self._lock:
            self._stop_http(server_id)
        shutil.rmtree(self._root(server_id))
        self._log_path(server_id).unlink(missing_ok=True)
        return {"ok": True}

    # ------------------------------------------------------------------ overview
    def overview(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        running = self._running_info(server_id)
        if running:
            try:
                self._ensure_http(server_id, cfg)
            except Exception:
                pass
        kind = self._kind_for(cfg)
        jar = self._game_dir(server_id) / self._jar_name(kind)
        content = self._read_content(server_id)
        items = content.get("items") or {}
        active_key = str(content.get("active_resourcepack") or "")
        active_item = items.get(active_key) if active_key else None
        addresses = _local_addresses()
        preferred = next((a for a in addresses if a["radmin"]), None) or (addresses[0] if addresses else None)
        host = preferred["ip"] if preferred else ""
        port = int(running["port"]) if running and running.get("port") else int(cfg.get("port") or 25565)
        return {
            "id": server_id,
            "name": cfg.get("name") or "Сервер",
            "mc_version": cfg.get("mc_version") or "",
            "loader": cfg.get("loader") or "vanilla",
            "loader_version": cfg.get("loader_version") or "",
            "kind_label": "Fabric" if kind == "fabric" else "Vanilla",
            "port": port,
            "memory_mb": int(cfg.get("memory_mb") or 2048),
            "eula_accepted": bool(cfg.get("eula_accepted")),
            "prepared": self._is_prepared(server_id, cfg),
            "prepared_at": float(cfg.get("prepared_at") or 0),
            "jar_path": str(jar),
            "jar_size": jar.stat().st_size if jar.is_file() else 0,
            "server_dir": str(self._game_dir(server_id)),
            "running": bool(running),
            "pid": int(running["pid"]) if running else 0,
            "started_at": float(running["started_at"]) if running else 0,
            "addresses": addresses,
            "connect_host": host,
            "connect_address": f"{host}:{port}" if host else "",
            "radmin_found": bool(preferred and preferred.get("radmin")),
            "log_path": str(self._log_path(server_id)),
            "active_resourcepack": active_item.get("title") if isinstance(active_item, dict) else "",
            "mods_count": sum(1 for x in items.values() if isinstance(x, dict) and x.get("kind") == "mods"),
            "resourcepacks_count": sum(1 for x in items.values() if isinstance(x, dict) and x.get("kind") == "resourcepacks"),
            "created_at": float(cfg.get("created_at") or 0),
            "note": "Локальный Fabric-сервер загружает моды из папки server\\mods. Ресурспак раздаётся друзьям, пока открыт лаунчер; сервер работает, пока включён этот ПК." if kind == "fabric" else "Локальный Vanilla-сервер: моды не загружаются, ресурспаки и администрирование доступны. Сервер работает, пока включён этот ПК.",
        }

    # ------------------------------------------------------------------ prepare
    def prepare_task(self, server_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        if self._running_info(server_id):
            raise RuntimeError("Сначала остановите сервер")
        payload = payload or {}
        if not bool(payload.get("accept_eula")):
            raise ValueError("Подтвердите согласие с лицензионным соглашением Minecraft (EULA)")
        patch: dict[str, Any] = {"eula_accepted": True}
        if payload.get("port") not in (None, "", 0):
            patch["port"] = payload["port"]
        if payload.get("memory_mb") not in (None, "", 0):
            patch["memory_mb"] = payload["memory_mb"]
        self.update_server(server_id, patch)
        return self.mc.submit("server-prepare", f"Подготовка «{cfg['name']}»", lambda tid: self._prepare(tid, server_id))

    def _download(self, tid: str, url: str, dest: Path, expected_sha1: str, base: float, span: float, label: str) -> None:
        part = dest.with_suffix(dest.suffix + ".part")
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=(15, 120), allow_redirects=True) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            done = 0
            with open(part, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    self.tasks.check_cancelled(tid)
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        self.tasks.update(tid, progress=base + span * (done / total), message=f"{label}: {done // 1048576} / {max(1, total // 1048576)} МБ")
        if expected_sha1:
            if _sha1(part).lower() != expected_sha1.lower():
                part.unlink(missing_ok=True)
                raise RuntimeError(f"Контрольная сумма {label} не совпала. Попробуйте ещё раз.")
        os.replace(part, dest)

    def _resolve_fabric_loader(self, mc_version: str, current: str) -> str:
        if current:
            return current
        r = requests.get(f"https://meta.fabricmc.net/v2/versions/loader/{quote(mc_version)}", headers={"User-Agent": USER_AGENT}, timeout=20)
        r.raise_for_status()
        items = r.json() or []
        if not items:
            raise RuntimeError(f"Fabric не поддерживает Minecraft {mc_version}")
        version = str((items[0].get("loader") or {}).get("version") or "")
        if not version:
            raise RuntimeError("Не удалось определить версию загрузчика Fabric")
        return version

    def _prepare(self, tid: str, server_id: str) -> dict[str, Any]:
        with self._lock:
            if server_id in self._busy:
                raise RuntimeError("Для этого сервера уже выполняется операция")
            self._busy.add(server_id)
        try:
            cfg = self._read_cfg(server_id)
            mc_version = str(cfg.get("mc_version") or "").strip()
            kind = self._kind_for(cfg)
            sdir = self._game_dir(server_id)
            jar = sdir / self._jar_name(kind)
            self.tasks.update(tid, progress=0.03, message="Проверка Java…")
            java = ensure_java(
                self.store.runtimes_dir,
                required_java_major(mc_version),
                custom_path=self.store.settings.get("java_path") or "",
                auto_download=bool(self.store.settings.get("auto_download_java", True)),
                task_id=tid,
                tasks=self.tasks,
            )
            self.tasks.log(tid, f"Java: {java['name']} ({java['version']})")
            sha1 = ""
            if kind == "vanilla":
                self.tasks.update(tid, progress=0.35, message="Получение списка версий Mojang…")
                mr = requests.get("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", headers={"User-Agent": USER_AGENT}, timeout=20)
                mr.raise_for_status()
                entry = next((v for v in ((mr.json() or {}).get("versions") or []) if v.get("id") == mc_version), None)
                if not entry:
                    raise RuntimeError(f"Minecraft {mc_version} не найден в официальном списке версий")
                vr = requests.get(entry["url"], headers={"User-Agent": USER_AGENT}, timeout=20)
                vr.raise_for_status()
                srv = ((vr.json() or {}).get("downloads") or {}).get("server") or {}
                url = srv.get("url")
                sha1 = str(srv.get("sha1") or "")
                if not url:
                    raise RuntimeError(f"Для Minecraft {mc_version} нет официального server.jar")
                self._download(tid, url, jar, sha1, 0.42, 0.52, "Загрузка server.jar")
            else:
                self.tasks.update(tid, progress=0.35, message="Получение Fabric Meta…")
                loader_version = self._resolve_fabric_loader(mc_version, str(cfg.get("loader_version") or ""))
                if loader_version != cfg.get("loader_version"):
                    cfg["loader_version"] = loader_version
                    self._save_cfg(server_id, cfg)
                ir = requests.get("https://meta.fabricmc.net/v2/versions/installer", headers={"User-Agent": USER_AGENT}, timeout=20)
                ir.raise_for_status()
                installers = ir.json() or []
                installer = next((str(x.get("version")) for x in installers if x.get("stable")), str((installers[0] if installers else {}).get("version") or ""))
                if not installer:
                    raise RuntimeError("Не удалось определить версию установщика Fabric")
                url = f"https://meta.fabricmc.net/v2/versions/loader/{quote(mc_version)}/{quote(loader_version)}/{quote(installer)}/server/jar"
                self._download(tid, url, jar, "", 0.42, 0.52, "Загрузка Fabric Server Launcher")
                sha1 = _sha1(jar)
            rcon_port = int(cfg.get("rcon_port") or 0)
            if not rcon_port or rcon_port == int(cfg.get("port") or 0):
                rcon_port = _find_free_port(int(cfg.get("port") or 25565) + 10)
            password = str(cfg.get("rcon_password") or "") or secrets.token_hex(10)
            (sdir / "eula.txt").write_text("# Подтверждено пользователем в Мини-Лаунчере\neula=true\n", encoding="utf-8")
            existing_props = _read_properties(sdir / "server.properties")
            prepared_props = {
                "server-port": str(cfg.get("port") or 25565),
                "server-ip": "",
                "enable-rcon": "true",
                "rcon.port": str(rcon_port),
                "rcon.password": password,
                "broadcast-rcon-to-ops": "false",
            }
            if "online-mode" not in existing_props:
                prepared_props["online-mode"] = "false"
            if "motd" not in existing_props:
                prepared_props["motd"] = "Mini Launcher Server"
            _set_properties(sdir / "server.properties", prepared_props)
            cfg = self._read_cfg(server_id)
            cfg["prepared_key"] = self._prepared_key(cfg, kind)
            cfg["prepared_at"] = now_ts()
            cfg["jar_name"] = jar.name
            cfg["jar_sha1"] = sha1 or _sha1(jar)
            cfg["rcon_port"] = rcon_port
            cfg["rcon_password"] = password
            cfg["eula_accepted"] = True
            cfg["eula_accepted_at"] = cfg.get("eula_accepted_at") or now_ts()
            self._save_cfg(server_id, cfg)
            self.tasks.update(tid, progress=0.96, message="Сервер подготовлен")
            return self.overview(server_id)
        finally:
            with self._lock:
                self._busy.discard(server_id)

    # ------------------------------------------------------------------ resource pack HTTP
    def _ensure_http(self, server_id: str, cfg: dict[str, Any]) -> None:
        with self._lock:
            if server_id in self._http:
                return
        content = self._read_content(server_id)
        key = str(content.get("active_resourcepack") or "")
        item = (content.get("items") or {}).get(key) if key else None
        if not isinstance(item, dict):
            return
        rp_dir = self._game_dir(server_id) / "resourcepacks"
        path = rp_dir / safe_filename(str(item.get("filename") or ""))
        if not path.is_file():
            return
        port = int(cfg.get("rcon_port") or 0) + 10
        if not port or not _port_free(port):
            port = _find_free_port(int(cfg.get("port") or 25565) + 20)
        handler = functools.partial(_QuietHandler, directory=str(rp_dir))
        httpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True, name=f"server-rp-{server_id}")
        thread.start()
        with self._lock:
            self._http[server_id] = {"server": httpd, "thread": thread, "port": port}

    def _http_port(self, server_id: str) -> int:
        with self._lock:
            cur = self._http.get(server_id)
            return int(cur["port"]) if cur else 0

    def _stop_http(self, server_id: str) -> None:
        with self._lock:
            cur = self._http.pop(server_id, None)
        if cur:
            try:
                cur["server"].shutdown()
                cur["server"].server_close()
            except Exception:
                pass

    # ------------------------------------------------------------------ start / stop
    def start_task(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        return self.mc.submit("server-start", f"Запуск «{cfg['name']}»", lambda tid: self._start(tid, server_id))

    def _start(self, tid: str, server_id: str) -> dict[str, Any]:
        with self._lock:
            if server_id in self._busy:
                raise RuntimeError("Для этого сервера уже выполняется операция")
            if self._running_info(server_id):
                raise RuntimeError("Сервер уже запущен")
            self._busy.add(server_id)
        http_started = False
        try:
            cfg = self._read_cfg(server_id)
            if not cfg.get("eula_accepted") or not self._is_prepared(server_id, cfg):
                raise RuntimeError("Сервер ещё не подготовлен или изменились настройки. Нажмите «Подготовить сервер».")
            sdir = self._game_dir(server_id)
            jar = sdir / self._jar_name(self._kind_for(cfg))
            port = int(cfg.get("port") or 25565)
            if not _port_free(port):
                raise RuntimeError(f"Порт {port} уже занят. Измените порт сервера.")
            self.tasks.update(tid, progress=0.15, message="Проверка Java…")
            java = ensure_java(
                self.store.runtimes_dir,
                required_java_major(str(cfg.get("mc_version") or "")),
                custom_path=self.store.settings.get("java_path") or "",
                auto_download=bool(self.store.settings.get("auto_download_java", True)),
                task_id=tid,
                tasks=self.tasks,
            )
            exe = java.get("javaw_path") or java.get("java_path")
            if exe and str(exe).lower().endswith("java.exe"):
                cand = Path(exe).with_name("javaw.exe")
                if cand.is_file():
                    exe = str(cand)
            rcon_port = int(cfg.get("rcon_port") or 0)
            if not rcon_port or not _port_free(rcon_port):
                rcon_port = _find_free_port(port + 10)
                cfg["rcon_port"] = rcon_port
            if not cfg.get("rcon_password"):
                cfg["rcon_password"] = secrets.token_hex(10)
            self._save_cfg(server_id, cfg)
            current_props = _read_properties(sdir / "server.properties")
            props = {
                "server-port": str(port),
                "server-ip": "",
                "enable-rcon": "true",
                "rcon.port": str(rcon_port),
                "rcon.password": str(cfg["rcon_password"]),
                "broadcast-rcon-to-ops": "false",
            }
            if "online-mode" not in current_props:
                props["online-mode"] = "false"
            content = self._read_content(server_id)
            key = str(content.get("active_resourcepack") or "")
            item = (content.get("items") or {}).get(key) if key else None
            if isinstance(item, dict):
                rp_path = sdir / "resourcepacks" / safe_filename(str(item.get("filename") or ""))
                if rp_path.is_file():
                    self._ensure_http(server_id, cfg)
                    rp_port = self._http_port(server_id)
                    host = _preferred_host()
                    props["resource-pack"] = f"http://{host}:{rp_port}/{quote(rp_path.name)}"
                    props["resource-pack-sha1"] = _sha1(rp_path)
                    http_started = True
                    self.tasks.log(tid, f"Ресурспак: {rp_path.name} → http://{host}:{rp_port}/")
                else:
                    props["resource-pack"] = ""
                    props["resource-pack-sha1"] = ""
            else:
                props["resource-pack"] = ""
                props["resource-pack-sha1"] = ""
            _set_properties(sdir / "server.properties", props)
            info = system_info()
            memory = clamp(int(cfg.get("memory_mb") or 2048), 512, max(1024, int(info.get("ram_total_mb") or 8192) - 512))
            cmd = [str(exe), f"-Xms{min(512, memory)}M", f"-Xmx{memory}M", "-jar", str(jar), "nogui"]
            log_path = self._log_path(server_id)
            log_file = open(log_path, "ab", buffering=0)
            header = f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} | сервер {cfg.get('name')} | {cfg.get('mc_version')} {self._kind_for(cfg)} | порт {port} =====\n"
            log_file.write((header + " ".join(f'"{a}"' if " " in a else a for a in cmd) + "\n").encode("utf-8", errors="replace"))
            try:
                proc = subprocess.Popen(cmd, cwd=str(sdir), stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, startupinfo=_hidden_startupinfo(), close_fds=True)
            except Exception:
                log_file.close()
                raise
            started = now_ts()
            time.sleep(0.9)
            code = proc.poll()
            if code is not None:
                try:
                    log_file.write(f"\n===== Сервер завершился при запуске с кодом {code} =====\n".encode("utf-8"))
                    log_file.close()
                except Exception:
                    pass
                self._stop_http(server_id)
                tail = self._read_tail(log_path, 8)
                raise RuntimeError("Сервер завершился сразу после запуска. " + (" | ".join(tail[-4:]) if tail else "Откройте лог сервера."))
            with self._lock:
                self._active[server_id] = {"pid": proc.pid, "started_at": started, "port": port, "process": proc, "log_file": log_file}
            save_json(self._state_path(server_id), {"pid": proc.pid, "started_at": started, "port": port})
            threading.Thread(target=self._monitor, args=(server_id, proc, log_file, started, log_path), daemon=True, name=f"server-monitor-{server_id}").start()
            self.tasks.update(tid, progress=0.95, message="Сервер запущен")
            overview = self.overview(server_id)
            overview["pid"] = proc.pid
            overview["running"] = True
            return overview
        except Exception:
            if http_started:
                self._stop_http(server_id)
            raise
        finally:
            with self._lock:
                self._busy.discard(server_id)

    def _monitor(self, server_id: str, proc: subprocess.Popen, log_file: Any, started: float, log_path: Path) -> None:
        try:
            code = proc.wait()
        except Exception:
            code = -1
        try:
            log_file.write(f"\n===== Сервер остановлен, код {code} =====\n".encode("utf-8"))
            log_file.close()
        except Exception:
            pass
        with self._lock:
            cur = self._active.get(server_id)
            if cur and cur.get("pid") == proc.pid:
                self._active.pop(server_id, None)
        self._stop_http(server_id)
        try:
            state = load_json(self._state_path(server_id), None)
            if isinstance(state, dict) and int(state.get("pid") or 0) == proc.pid:
                save_json(self._state_path(server_id), {"pid": 0, "started_at": 0, "port": 0, "last_exit": int(code), "ended_at": now_ts()})
        except Exception:
            pass
        try:
            with open(self.store.logs_dir / "launcher.log", "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{server_id}] Сервер завершён, код {code}\n")
        except OSError:
            pass

    def stop_server(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        info = self._running_info(server_id)
        if not info:
            raise RuntimeError("Сервер не запущен")
        pid = int(info["pid"])
        rcon_port = int(cfg.get("rcon_port") or 0)
        if rcon_port and cfg.get("rcon_password"):
            try:
                _rcon_command(rcon_port, str(cfg.get("rcon_password")), "stop", timeout=3.0, ignore_close=True)
            except Exception:
                pass
            deadline = time.time() + 12
            while time.time() < deadline and _pid_alive(pid):
                time.sleep(0.25)
        if _pid_alive(pid):
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW, startupinfo=_hidden_startupinfo())
            except Exception as exc:
                raise RuntimeError(f"Не удалось остановить сервер: {exc}")
        time.sleep(0.4)
        self._stop_http(server_id)
        with self._lock:
            cur = self._active.get(server_id)
            if cur and int(cur.get("pid") or 0) == pid:
                self._active.pop(server_id, None)
        try:
            save_json(self._state_path(server_id), {"pid": 0, "started_at": 0, "port": 0, "stopped_at": now_ts()})
        except Exception:
            pass
        try:
            with open(self._log_path(server_id), "a", encoding="utf-8") as f:
                f.write(f"\n===== Остановка сервера по запросу (PID {pid}) =====\n")
        except OSError:
            pass
        return {"ok": True, "message": "Сервер остановлен", "overview": self.overview(server_id)}

    # ------------------------------------------------------------------ content catalog
    def list_content(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        content = self._read_content(server_id)
        items = []
        for key, item in (content.get("items") or {}).items():
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "")
            folder = self._game_dir(server_id) / ("mods" if kind == "mods" else "resourcepacks")
            path = folder / safe_filename(str(item.get("filename") or ""))
            items.append({**item, "key": key, "exists": path.is_file(), "active": key == content.get("active_resourcepack")})
        items.sort(key=lambda x: (x.get("kind") or "", x.get("title") or ""))
        active = content.get("active_resourcepack") or ""
        return {
            "items": items,
            "active_resourcepack": active,
            "mods_supported": self._kind_for(cfg) == "fabric",
            "counts": {"mods": sum(1 for x in items if x.get("kind") == "mods"), "resourcepacks": sum(1 for x in items if x.get("kind") == "resourcepacks")},
        }

    def search_content(self, server_id: str, kind: str, query: str, offset: int = 0) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        if kind not in ("mods", "resourcepacks"):
            raise ValueError("Неизвестный тип контента")
        if kind == "mods" and self._kind_for(cfg) != "fabric":
            return {"items": [], "total": 0, "offset": 0, "note": "Моды поддерживаются только для Fabric-серверов. Создайте Fabric-сервер или добавьте ресурспак."}
        facets: list[list[str]] = [["project_type:mod" if kind == "mods" else "project_type:resourcepack"]]
        mc_version = str(cfg.get("mc_version") or "").strip()
        if mc_version and mc_version != "all":
            facets.append([f"versions:{mc_version}"])
        if kind == "mods" and self._kind_for(cfg) == "fabric":
            facets.append(["categories:fabric"])
        params = {
            "query": query or "",
            "facets": json.dumps(facets, ensure_ascii=False),
            "limit": 10,
            "offset": int(offset or 0),
            "index": "relevance" if (query or "").strip() else "downloads",
        }
        r = requests.get(f"{MODRINTH_API}/search", params=params, headers={"User-Agent": USER_AGENT}, timeout=20)
        r.raise_for_status()
        data = r.json() or {}
        hits = data.get("hits") or []
        items = []
        for h in hits:
            items.append({
                "project_id": h.get("project_id") or h.get("id") or "",
                "title": h.get("title") or "",
                "description": h.get("description") or "",
                "icon_url": h.get("icon_url") or "",
                "author": h.get("author") or "",
                "downloads": int(h.get("downloads") or 0),
                "kind": kind,
            })
        return {"items": items, "total": int(data.get("total_hits") or len(items)), "offset": int(offset or 0), "note": ""}

    def _modrinth_versions(self, project_id: str, kind: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        r = requests.get(f"{MODRINTH_API}/project/{quote(project_id)}/version", headers={"User-Agent": USER_AGENT}, timeout=20)
        r.raise_for_status()
        versions = r.json() or []
        mc = str(cfg.get("mc_version") or "")
        loader = self._kind_for(cfg)
        result = []
        for v in versions:
            if mc and mc not in (v.get("game_versions") or []):
                continue
            if kind == "mods" and loader == "fabric" and "fabric" not in (v.get("loaders") or []):
                continue
            result.append(v)
        result.sort(key=lambda v: (0 if v.get("version_type") == "release" else 1, -(int(v.get("date_published") or 0) if str(v.get("date_published") or "").isdigit() else 0)))
        return result

    def content_detail(self, server_id: str, project_id: str, kind: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        if kind not in ("mods", "resourcepacks"):
            raise ValueError("Неизвестный тип контента")
        if kind == "mods" and self._kind_for(cfg) != "fabric":
            raise ValueError("Моды поддерживаются только для Fabric-серверов")
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id or ""):
            raise ValueError("Некорректный проект")
        catalog = getattr(self.mc, "catalog", None) if self.mc is not None else None
        if catalog is None:
            raise RuntimeError("Каталог недоступен")
        fake_instance = {
            "mc_version": str(cfg.get("mc_version") or ""),
            "loader": "fabric" if kind == "mods" else "vanilla",
        }
        detail = catalog.mr_detail(project_id, fake_instance)
        expected = "mod" if kind == "mods" else "resourcepack"
        if detail.get("project_type") != expected:
            raise ValueError("Проект не подходит для этого раздела сервера")
        detail["server_mc_version"] = fake_instance["mc_version"]
        detail["server_kind"] = kind
        return detail

    def install_content_task(self, server_id: str, project_id: str, kind: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        if kind not in ("mods", "resourcepacks"):
            raise ValueError("Неизвестный тип контента")
        if kind == "mods" and self._kind_for(cfg) != "fabric":
            raise ValueError("Моды поддерживаются только для Fabric-серверов")
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id or ""):
            raise ValueError("Некорректный проект")
        return self.mc.submit("server-content", "Установка на сервер", lambda tid: self._install_content(tid, server_id, project_id, kind))

    def _download_modrinth_file(self, tid: str, url: str, dest: Path, expected_sha1: str, label: str) -> None:
        part = dest.with_suffix(dest.suffix + ".part")
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=(15, 120), allow_redirects=True) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            done = 0
            with open(part, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    self.tasks.check_cancelled(tid)
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        self.tasks.update(tid, message=f"{label}: {done // 1048576} / {max(1, total // 1048576)} МБ")
        if expected_sha1 and _sha1(part).lower() != expected_sha1.lower():
            part.unlink(missing_ok=True)
            raise RuntimeError(f"Контрольная сумма файла «{label}» не совпала")
        os.replace(part, dest)

    def _install_content(self, tid: str, server_id: str, project_id: str, kind: str, depth: int = 0, seen: set[str] | None = None) -> dict[str, Any]:
        seen = seen or set()
        if project_id in seen or depth > 4:
            return {"installed": []}
        seen.add(project_id)
        cfg = self._read_cfg(server_id)
        versions = self._modrinth_versions(project_id, kind, cfg)
        if not versions:
            raise RuntimeError(f"Нет совместимой версии для Minecraft {cfg.get('mc_version')} ({self._kind_for(cfg)})")
        version = versions[0]
        files = version.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not primary or not primary.get("url"):
            raise RuntimeError("У версии проекта нет файла для скачивания")
        filename = safe_filename(str(primary.get("filename") or f"{project_id}.jar"))
        folder = self._game_dir(server_id) / ("mods" if kind == "mods" else "resourcepacks")
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / filename
        self.tasks.update(tid, message=f"Скачивание {filename}…")
        self._download_modrinth_file(tid, str(primary["url"]), dest, str((primary.get("hashes") or {}).get("sha1") or ""), filename)
        info_r = requests.get(f"{MODRINTH_API}/project/{quote(project_id)}", headers={"User-Agent": USER_AGENT}, timeout=20)
        info = info_r.json() if info_r.ok else {}
        title = str(info.get("title") or version.get("name") or project_id)
        key = f"modrinth:{project_id}"
        content = self._read_content(server_id)
        content["items"][key] = {
            "source": "modrinth",
            "project_id": project_id,
            "title": title,
            "icon_url": info.get("icon_url") or "",
            "filename": filename,
            "kind": kind,
            "version_id": version.get("id") or "",
            "version_number": version.get("version_number") or "",
            "installed_at": now_ts(),
        }
        if kind == "resourcepacks" and not content.get("active_resourcepack"):
            content["active_resourcepack"] = key
        self._save_content(server_id, content)
        installed = [{"project_id": project_id, "title": title, "filename": filename, "kind": kind}]
        if kind == "mods":
            for dep in version.get("dependencies") or []:
                if (dep.get("dependency_type") == "required") and dep.get("project_id"):
                    try:
                        res = self._install_content(tid, server_id, str(dep["project_id"]), "mods", depth + 1, seen)
                        installed.extend(res.get("installed") or [])
                    except Exception as exc:
                        self.tasks.log(tid, f"Зависимость {dep.get('project_id')} не установлена: {exc}")
        return {"installed": installed}

    def delete_content(self, server_id: str, key: str) -> dict[str, Any]:
        content = self._read_content(server_id)
        item = (content.get("items") or {}).get(key)
        if not isinstance(item, dict):
            raise KeyError("Элемент не найден")
        kind = str(item.get("kind") or "")
        if kind in ("mods", "resourcepacks"):
            folder = self._game_dir(server_id) / kind
            try:
                (folder / safe_filename(str(item.get("filename") or ""))).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        content["items"].pop(key, None)
        if content.get("active_resourcepack") == key:
            content["active_resourcepack"] = ""
        self._save_content(server_id, content)
        return {"ok": True, **self.list_content(server_id)}

    def set_active_resourcepack(self, server_id: str, key: str) -> dict[str, Any]:
        content = self._read_content(server_id)
        item = (content.get("items") or {}).get(key)
        if not isinstance(item, dict) or item.get("kind") != "resourcepacks":
            raise KeyError("Ресурспак не найден")
        content["active_resourcepack"] = "" if content.get("active_resourcepack") == key else key
        self._save_content(server_id, content)
        note = "Изменение активного ресурспака применится после перезапуска сервера." if self._running_info(server_id) else ""
        return {"ok": True, "note": note, **self.list_content(server_id)}

    # ------------------------------------------------------------------ server.properties
    def get_properties(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        sdir = self._game_dir(server_id)
        protected = {"server-ip", "enable-rcon", "rcon.port", "rcon.password", "broadcast-rcon-to-ops", "resource-pack", "resource-pack-sha1"}
        props = _read_properties(sdir / "server.properties")
        props = {k: v for k, v in props.items() if k not in protected}
        props.setdefault("server-port", str(cfg.get("port") or 25565))
        return {
            "properties": props,
            "path": str(sdir / "server.properties"),
            "running": bool(self._running_info(server_id)),
            "note": "server-ip, RCON и resource-pack управляются лаунчером автоматически и здесь скрыты. Изменения применяются после перезапуска сервера.",
        }

    def save_properties(self, server_id: str, values: dict[str, Any]) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        if not isinstance(values, dict):
            raise ValueError("Некорректные параметры сервера")
        protected = {"server-ip", "enable-rcon", "rcon.port", "rcon.password", "broadcast-rcon-to-ops", "resource-pack", "resource-pack-sha1"}
        updates: dict[str, str] = {}
        for key, value in values.items():
            k = str(key or "").strip()
            if not k or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", k):
                continue
            if k in protected:
                continue
            v = str(value if value is not None else "").replace("\r", " ").replace("\n", " ")[:1000]
            updates[k] = v
        if not updates:
            raise ValueError("Нет параметров для сохранения")
        port_text = updates.pop("server-port", None)
        if port_text is not None:
            try:
                port = int(port_text)
            except (TypeError, ValueError):
                raise ValueError("Порт должен быть числом от 1024 до 65535")
            if port != int(cfg.get("port") or 0):
                self.update_server(server_id, {"port": port})
                cfg = self._read_cfg(server_id)
            updates["server-port"] = str(port)
        else:
            updates["server-port"] = str(cfg.get("port") or 25565)
        sdir = self._game_dir(server_id)
        protected_values = {
            "server-port": str(cfg.get("port") or 25565),
            "server-ip": "",
            "enable-rcon": "true",
            "rcon.port": str(cfg.get("rcon_port") or 0),
            "rcon.password": str(cfg.get("rcon_password") or ""),
            "broadcast-rcon-to-ops": "false",
        }
        if cfg.get("rcon_port") and cfg.get("rcon_password"):
            protected_values["enable-rcon"] = "true"
        else:
            protected_values.pop("enable-rcon", None)
            protected_values.pop("rcon.port", None)
            protected_values.pop("rcon.password", None)
        _set_properties(sdir / "server.properties", {**updates, **protected_values})
        running = bool(self._running_info(server_id))
        return {"ok": True, **self.get_properties(server_id), "note": "Параметры сохранены. Если сервер запущен, перезапустите его для применения всех изменений." if running else "Параметры сохранены. Они применятся при следующем запуске сервера."}

    # ------------------------------------------------------------------ backups
    def _backup_dir(self, server_id: str) -> Path:
        path = self._root(server_id) / "backups"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _backup_path(self, server_id: str, filename: str) -> Path:
        name = str(filename or "").strip()
        if not re.fullmatch(r"backup-[0-9A-Za-z_.-]+\.zip", name):
            raise ValueError("Некорректное имя бекапа")
        path = (self._backup_dir(server_id) / name).resolve()
        if path.parent != self._backup_dir(server_id).resolve():
            raise ValueError("Некорректное имя бекапа")
        return path

    def list_backups(self, server_id: str) -> dict[str, Any]:
        self._read_cfg(server_id)
        bdir = self._backup_dir(server_id)
        items: list[dict[str, Any]] = []
        for p in bdir.iterdir():
            if p.is_file() and re.fullmatch(r"backup-[0-9A-Za-z_.-]+\.zip", p.name):
                try:
                    st = p.stat()
                    items.append({"filename": p.name, "size": st.st_size, "created_at": st.st_mtime})
                except OSError:
                    pass
        items.sort(key=lambda x: -float(x.get("created_at") or 0))
        return {"items": items, "dir": str(bdir)}

    def create_backup_task(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        return self.mc.submit("server-backup", f"Бекап «{cfg['name']}»", lambda tid: self._create_backup(tid, server_id))

    def _create_backup(self, tid: str, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        sdir = self._game_dir(server_id)
        bdir = self._backup_dir(server_id)
        running = bool(self._running_info(server_id))
        save_disabled = False
        if running:
            try:
                self._rcon(server_id, "save-off", timeout=4.0)
                self._rcon(server_id, "save-all flush", timeout=8.0)
                save_disabled = True
                self.tasks.update(tid, message="Сохранение мира и сборка бекапа…")
                time.sleep(0.8)
            except Exception as exc:
                raise RuntimeError(f"Не удалось подготовить сервер к бекапу: {exc}")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = f"backup-{stamp}.zip"
        target = bdir / name
        n = 2
        while target.exists():
            name = f"backup-{stamp}-{n}.zip"
            target = bdir / name
            n += 1
        tmp = bdir / (name + ".part")
        files_count = 0
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for dirname in ("world", "mods", "resourcepacks", "config"):
                    folder = sdir / dirname
                    if folder.is_dir():
                        zf.writestr(dirname + "/", "")
                        for path in folder.rglob("*"):
                            if path.is_dir() or path.name == "session.lock" or path.name.endswith(".part"):
                                continue
                            self.tasks.check_cancelled(tid)
                            rel = path.relative_to(sdir).as_posix()
                            zf.write(path, rel)
                            files_count += 1
                for filename in ("server.properties", "eula.txt", "ops.json", "whitelist.json", "banned-players.json", "banned-ips.json", "usercache.json"):
                    path = sdir / filename
                    if path.is_file():
                        zf.write(path, filename)
                        files_count += 1
                content = self._root(server_id) / "content.json"
                if content.is_file():
                    zf.write(content, ".mini/content.json")
                    files_count += 1
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        finally:
            if save_disabled:
                try:
                    self._rcon(server_id, "save-on", timeout=4.0)
                except Exception:
                    pass
        st = target.stat()
        self.tasks.update(tid, progress=0.96, message="Бекап создан")
        return {"filename": name, "size": st.st_size, "created_at": st.st_mtime, "files": files_count, "backup": list(self.list_backups(server_id)["items"])}

    def delete_backup(self, server_id: str, filename: str) -> dict[str, Any]:
        path = self._backup_path(server_id, filename)
        if not path.is_file():
            raise KeyError("Бекап не найден")
        path.unlink()
        return {"ok": True, **self.list_backups(server_id)}

    def restore_backup_task(self, server_id: str, filename: str) -> dict[str, Any]:
        path = self._backup_path(server_id, filename)
        if not path.is_file():
            raise KeyError("Бекап не найден")
        if self._running_info(server_id):
            raise RuntimeError("Сначала остановите сервер, затем восстанавливайте бекап")
        cfg = self._read_cfg(server_id)
        return self.mc.submit("server-restore", f"Восстановление «{cfg['name']}»", lambda tid: self._restore_backup(tid, server_id, filename))

    def _restore_backup(self, tid: str, server_id: str, filename: str) -> dict[str, Any]:
        if self._running_info(server_id):
            raise RuntimeError("Сначала остановите сервер")
        cfg = self._read_cfg(server_id)
        sdir = self._game_dir(server_id)
        bdir = self._backup_dir(server_id)
        path = self._backup_path(server_id, filename)
        tmp = bdir / ".restore-tmp"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(path) as zf:
                for member in zf.infolist():
                    name = member.filename.replace("\\", "/")
                    parts = [p for p in name.split("/") if p]
                    if not parts or any(p in ("..", ".") for p in parts) or name.startswith("/") or ":" in name:
                        raise RuntimeError("Бекап содержит недопустимые пути")
                zf.extractall(tmp)
            swapped: list[tuple[Path, Path]] = []
            try:
                for dirname in ("world", "mods", "resourcepacks", "config"):
                    src = tmp / dirname
                    if not src.is_dir():
                        continue
                    dst = sdir / dirname
                    old = dst.with_name(dst.name + ".restore-old")
                    if old.exists():
                        shutil.rmtree(old, ignore_errors=True)
                    if dst.exists():
                        dst.rename(old)
                    shutil.move(str(src), str(dst))
                    swapped.append((dst, old))
                for filename_item in ("server.properties", "eula.txt", "ops.json", "whitelist.json", "banned-players.json", "banned-ips.json", "usercache.json"):
                    src = tmp / filename_item
                    if src.is_file():
                        shutil.copy2(src, sdir / filename_item)
                mini_content = tmp / ".mini" / "content.json"
                if mini_content.is_file():
                    shutil.copy2(mini_content, self._root(server_id) / "content.json")
                for dst, old in swapped:
                    shutil.rmtree(old, ignore_errors=True)
            except Exception:
                for dst, old in reversed(swapped):
                    if dst.exists():
                        shutil.rmtree(dst, ignore_errors=True)
                    if old.exists():
                        try:
                            old.rename(dst)
                        except OSError:
                            pass
                raise
            _set_properties(
                sdir / "server.properties",
                {
                    "server-port": str(cfg.get("port") or 25565),
                    "server-ip": "",
                    "enable-rcon": "true" if cfg.get("rcon_port") and cfg.get("rcon_password") else "false",
                    "rcon.port": str(cfg.get("rcon_port") or 0),
                    "rcon.password": str(cfg.get("rcon_password") or ""),
                    "broadcast-rcon-to-ops": "false",
                    "resource-pack": "",
                    "resource-pack-sha1": "",
                },
            )
            self.tasks.update(tid, progress=0.96, message="Бекап восстановлен")
            return {"filename": filename, "overview": self.overview(server_id)}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def open_backups_folder(self, server_id: str) -> dict[str, Any]:
        path = self._backup_dir(server_id)
        os.startfile(str(path))  # noqa: S606
        return {"ok": True, "path": str(path)}

    # ------------------------------------------------------------------ RCON / admin
    def _rcon(self, server_id: str, command: str, timeout: float = 6.0, ignore_close: bool = False) -> str:
        cfg = self._read_cfg(server_id)
        if not self._running_info(server_id):
            raise RuntimeError("Сервер не запущен")
        port = int(cfg.get("rcon_port") or 0)
        password = str(cfg.get("rcon_password") or "")
        if not port or not password:
            raise RuntimeError("RCON не настроен — подготовьте сервер заново")
        return _rcon_command(port, password, command, timeout=timeout, ignore_close=ignore_close)

    def console_command(self, server_id: str, command: str) -> dict[str, Any]:
        cmd = str(command or "").strip().replace("\r", " ").replace("\n", " ")[:1000]
        if not cmd:
            raise ValueError("Введите команду")
        self._read_cfg(server_id)
        output = self._rcon(server_id, cmd)
        low = cmd.lower()
        if low.startswith("kick "):
            parts = cmd.split(None, 2)
            if len(parts) >= 2 and not self._kick_failed(output):
                self._record_kick(server_id, parts[1], parts[2] if len(parts) > 2 else "")
        time.sleep(0.15)
        return {"ok": True, "command": cmd, "output": output or "Команда отправлена", "moderation": self.get_moderation(server_id), "overview": self.overview(server_id)}

    @staticmethod
    def _kick_failed(output: str) -> bool:
        low = str(output or "").lower()
        return any(
            marker in low
            for marker in (
                "no player was found",
                "player not found",
                "could not find",
                "not online",
                "could not kick",
                "unable to kick",
                "не найден",
                "нет игрока",
            )
        )

    def _record_kick(self, server_id: str, name: str, reason: str) -> None:
        path = self._root(server_id) / "kick-history.json"
        raw = load_json(path, [])
        items = raw if isinstance(raw, list) else []
        items.insert(0, {"name": name, "reason": reason or "", "at": now_ts()})
        with self._lock:
            save_json(path, items[:100])

    def _parse_online(self, output: str) -> tuple[list[str], int, int]:
        names: list[str] = []
        online = 0
        max_players = 20
        m = re.search(r"There are (\d+) of a max of (\d+) players online:?(.*)", output or "", re.I)
        if m:
            online = int(m.group(1))
            max_players = int(m.group(2))
            rest = (m.group(3) or "").strip()
            if rest:
                names = [x.strip() for x in rest.split(",") if x.strip()]
        return names, online or len(names), max_players

    def get_moderation(self, server_id: str) -> dict[str, Any]:
        cfg = self._read_cfg(server_id)
        sdir = self._game_dir(server_id)

        def read_list(name: str) -> list[dict[str, Any]]:
            raw = load_json(sdir / name, [])
            return raw if isinstance(raw, list) else []

        banned = []
        for x in read_list("banned-players.json"):
            if isinstance(x, dict):
                banned.append({"name": x.get("name") or "", "reason": x.get("reason") or "", "source": x.get("source") or "", "created": x.get("created") or ""})
        banned_ips = []
        for x in read_list("banned-ips.json"):
            if isinstance(x, dict):
                banned_ips.append({"ip": x.get("ip") or "", "reason": x.get("reason") or "", "source": x.get("source") or ""})
        ops = [str(x.get("name") or "") for x in read_list("ops.json") if isinstance(x, dict) and x.get("name")]
        whitelist = [str(x.get("name") or "") for x in read_list("whitelist.json") if isinstance(x, dict) and x.get("name")]
        raw_kicks = load_json(self._root(server_id) / "kick-history.json", [])
        kicks = [x for x in raw_kicks if isinstance(x, dict)][:50] if isinstance(raw_kicks, list) else []
        running = bool(self._running_info(server_id))
        online: list[str] = []
        online_count = 0
        max_players = 20
        online_error = ""
        if running:
            try:
                out = self._rcon(server_id, "list", timeout=4.0)
                online, online_count, max_players = self._parse_online(out)
            except Exception as exc:
                online_error = f"Список игроков временно недоступен: {exc}"
        return {
            "running": running,
            "online": online,
            "online_count": online_count,
            "max_players": max_players,
            "online_error": online_error,
            "banned": banned,
            "banned_ips": banned_ips,
            "ops": ops,
            "whitelist": whitelist,
            "kicks": kicks,
            "rcon_ready": running and not online_error,
        }

    def player_action(self, server_id: str, action: str, player: str, reason: str = "") -> dict[str, Any]:
        self._read_cfg(server_id)
        name = str(player or "").strip()
        if not PLAYER_RE.fullmatch(name):
            raise ValueError("Некорректный ник игрока")
        reason = str(reason or "").strip().replace("\r", " ").replace("\n", " ")[:80]
        action = str(action or "").strip().lower()
        if action == "kick":
            cmd = f"kick {name}" + (f" {reason}" if reason else " Kicked by admin")
        elif action == "ban":
            cmd = f"ban {name}" + (f" {reason}" if reason else " Banned by admin")
        elif action == "unban":
            cmd = f"pardon {name}"
        elif action == "op":
            cmd = f"op {name}"
        elif action == "deop":
            cmd = f"deop {name}"
        elif action == "whitelist_add":
            cmd = f"whitelist add {name}"
        elif action == "whitelist_remove":
            cmd = f"whitelist remove {name}"
        else:
            raise ValueError("Неизвестное действие")
        output = self._rcon(server_id, cmd)
        if action == "kick" and not self._kick_failed(output):
            self._record_kick(server_id, name, reason)
        time.sleep(0.25)
        return {"ok": True, "message": output or "Команда выполнена", "action": action, "player": name, "moderation": self.get_moderation(server_id)}

    # ------------------------------------------------------------------ log / folder
    def _read_tail(self, path: Path, tail: int) -> list[str]:
        if not path.is_file():
            return []
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return text.splitlines()[-max(5, int(tail)):]

    def get_log(self, server_id: str, tail: int = 200) -> dict[str, Any]:
        self._read_cfg(server_id)
        path = self._log_path(server_id)
        return {"ok": True, "text": "\n".join(self._read_tail(path, int(tail or 200))), "path": str(path)}

    def open_folder(self, server_id: str) -> dict[str, Any]:
        path = self._game_dir(server_id)
        os.startfile(str(path))  # noqa: S606
        return {"ok": True, "path": str(path)}

    def shutdown(self) -> None:
        with self._lock:
            ids = list(self._http.keys())
        for sid in ids:
            self._stop_http(sid)
