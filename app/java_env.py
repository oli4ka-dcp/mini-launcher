"""Поиск Java, подбор подходящей версии и загрузка Temurin JRE при необходимости."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import requests
from minecraft_launcher_lib import java_utils

from .tasks import TaskCancelled

USER_AGENT = "MiniLauncher/1.0 (+local desktop launcher)"
_ADOPTIUM_URL = "https://api.adoptium.net/v3/binary/latest/{major}/ga/windows/x64/jre/hotspot/normal/eclipse"
_detect_lock = threading.Lock()
_detect_cache: dict[str, Any] = {"ts": 0.0, "items": [], "extra": None}


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def system_info() -> dict[str, Any]:
    total_mb = 8192
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_mb = int(stat.ullTotalPhys / (1024 * 1024))
    except Exception:
        pass
    try:
        usage = shutil.disk_usage(str(Path.home().anchor or "C:\\"))
        free_gb = round(usage.free / (1024 ** 3), 1)
        total_gb = round(usage.total / (1024 ** 3), 1)
    except OSError:
        free_gb, total_gb = 0.0, 0.0
    return {
        "ram_total_mb": total_mb,
        "ram_recommended_mb": max(1024, min(8192, int(total_mb * 0.45 // 512 * 512))),
        "disk_free_gb": free_gb,
        "disk_total_gb": total_gb,
        "cpu_count": os.cpu_count() or 0,
    }


def parse_java_major(version: str | None) -> int:
    text = str(version or "").strip()
    m = re.match(r"^1\.(\d+)", text)
    if m:
        return int(m.group(1))
    m = re.match(r"^(\d+)", text)
    return int(m.group(1)) if m else 0


def _as_install_dir(path: str | os.PathLike) -> Path | None:
    p = Path(path)
    if p.is_file():
        p = p.parent
    if p.name.lower() == "bin":
        p = p.parent
    if (p / "bin").is_dir():
        return p
    return None


def _derive_binaries(install_dir: Path) -> tuple[Path | None, Path | None]:
    bin_dir = install_dir / "bin"
    java = bin_dir / "java.exe"
    javaw = bin_dir / "javaw.exe"
    return (java if java.is_file() else None, javaw if javaw.is_file() else (java if java.is_file() else None))


def probe_java(path: str | os.PathLike) -> dict[str, Any] | None:
    """Определяет версию и бинарники Java по каталогу установки или exe."""
    if not path:
        return None
    install_dir = _as_install_dir(path)
    if not install_dir:
        return None
    java_exe, javaw_exe = _derive_binaries(install_dir)
    if not java_exe:
        return None
    version = ""
    name = install_dir.name
    is_64bit = True
    try:
        info = java_utils.get_java_information(str(install_dir))
        version = str(info.get("version") or "")
        name = str(info.get("name") or name)
        is_64bit = bool(info.get("is_64bit", True))
        if info.get("java_path") and Path(info["java_path"]).is_file():
            java_exe = Path(info["java_path"])
        if info.get("javaw_path") and Path(info["javaw_path"]).is_file():
            javaw_exe = Path(info["javaw_path"])
    except Exception:
        release = install_dir / "release"
        try:
            text = release.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'JAVA_VERSION="([^"]+)"', text)
            if m:
                version = m.group(1)
        except OSError:
            pass
    major = parse_java_major(version)
    if major == 0:
        return None
    return {
        "name": name,
        "path": str(install_dir),
        "version": version,
        "major": major,
        "java_path": str(java_exe),
        "javaw_path": str(javaw_exe or java_exe),
        "is_64bit": is_64bit,
        "source": "custom" if False else "system",
    }


def _candidate_dirs(runtimes_dir: Path, extra_paths: list[str] | None = None) -> list[Path]:
    candidates: list[Path] = []
    if extra_paths:
        for p in extra_paths:
            if p:
                c = _as_install_dir(p)
                if c:
                    candidates.append(c)

    try:
        for p in java_utils.find_system_java_versions():
            c = _as_install_dir(p)
            if c:
                candidates.append(c)
    except Exception:
        pass

    # Рантаймы, скачанные лаунчером
    try:
        if runtimes_dir.is_dir():
            for child in runtimes_dir.iterdir():
                if child.is_dir():
                    for nested in [child] + [x for x in child.iterdir() if x.is_dir()]:
                        c = _as_install_dir(nested)
                        if c:
                            candidates.append(c)
    except OSError:
        pass

    # Типичные каталоги установки
    env_roots: list[str] = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(var)
        if val:
            env_roots.append(val)
    vendors = [
        os.path.join("Eclipse Adoptium", "*"),
        os.path.join("Eclipse Foundation", "*"),
        os.path.join("Java", "*"),
        os.path.join("Microsoft", "jdk-*"),
        os.path.join("Zulu", "*"),
        os.path.join("BellSoft", "*"),
        os.path.join("Amazon Corretto", "*"),
        os.path.join("AdoptOpenJDK", "*"),
        os.path.join("Programs", "Eclipse Adoptium", "*"),
        os.path.join(".jdks", "*"),
        os.path.join(".minecraft", "runtime", "*", "*"),
    ]
    for root in env_roots:
        for pattern in vendors:
            try:
                import glob

                for match in glob.glob(os.path.join(root, pattern)):
                    c = _as_install_dir(match)
                    if c:
                        candidates.append(c)
            except OSError:
                pass

    # Переменная JAVA_HOME
    jh = os.environ.get("JAVA_HOME")
    if jh:
        c = _as_install_dir(jh)
        if c:
            candidates.append(c)

    unique: list[Path] = []
    seen: set[str] = set()
    for c in candidates:
        key = str(c).lower()
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


def detect_java(runtimes_dir: str | os.PathLike, extra_paths: list[str] | None = None, force: bool = False) -> list[dict[str, Any]]:
    global _detect_cache
    runtimes = Path(runtimes_dir)
    extra_key = tuple(extra_paths or [])
    with _detect_lock:
        age = time.time() - float(_detect_cache.get("ts") or 0)
        if not force and age < 60 and _detect_cache.get("extra") == extra_key:
            return [dict(x) for x in _detect_cache["items"]]
    items: list[dict[str, Any]] = []
    for d in _candidate_dirs(runtimes, extra_paths):
        info = probe_java(d)
        if not info:
            continue
        if not info["is_64bit"]:
            continue
        low = str(d).lower()
        if "minilauncher" in low and "runtimes" in low:
            info["source"] = "launcher"
        elif extra_paths and any(str(Path(x)).lower() in low for x in extra_paths if x):
            info["source"] = "custom"
        else:
            info["source"] = "system"
        # Убираем дубли по javaw_path
        if any(x["javaw_path"].lower() == info["javaw_path"].lower() for x in items):
            continue
        items.append(info)
    items.sort(key=lambda x: (-x["major"], x["name"]))
    with _detect_lock:
        _detect_cache = {"ts": time.time(), "items": items, "extra": extra_key}
    return [dict(x) for x in items]


def _download_jre(major: int, dest_root: Path, task_id: str | None, tasks: Any) -> Path:
    final_dir = dest_root / f"temurin-{major}"
    existing = probe_java(final_dir)
    if existing:
        return Path(existing["path"])
    dest_root.mkdir(parents=True, exist_ok=True)
    archive = dest_root / f"temurin-{major}.zip.part"
    url = _ADOPTIUM_URL.format(major=major)
    headers = {"User-Agent": USER_AGENT}
    if task_id:
        tasks.update(task_id, message=f"Загрузка Java {major} (Temurin JRE)…", progress=0.05)
        tasks.log(task_id, f"Java {major} не найдена — скачиваю Temurin JRE")
    with requests.get(url, headers=headers, stream=True, timeout=(15, 120), allow_redirects=True) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        done = 0
        with open(archive, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if task_id:
                    tasks.check_cancelled(task_id)
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if task_id and total:
                    tasks.update(task_id, progress=0.05 + 0.6 * (done / total), message=f"Загрузка Java {major}: {done // 1048576} / {max(1, total // 1048576)} МБ")
    if task_id:
        tasks.update(task_id, message=f"Распаковка Java {major}…", progress=0.68)
    tmp_extract = dest_root / f"temurin-{major}.extracting"
    if tmp_extract.exists():
        shutil.rmtree(tmp_extract, ignore_errors=True)
    tmp_extract.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(tmp_extract)
        # Внутри архива одна корневая папка jdk-…-jre
        found = None
        for child in tmp_extract.iterdir():
            if _as_install_dir(child):
                found = child
                break
        if not found:
            raise RuntimeError("В архиве Java не найден каталог bin/javaw.exe")
        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        try:
            found.rename(final_dir)
        except OSError:
            shutil.copytree(found, final_dir, dirs_exist_ok=True)
    finally:
        try:
            archive.unlink(missing_ok=True)
        except OSError:
            pass
        shutil.rmtree(tmp_extract, ignore_errors=True)
    info = probe_java(final_dir)
    if not info:
        raise RuntimeError("Не удалось проверить скачанную Java")
    return Path(info["path"])


def required_java_major(mc_version: str, version_json: dict[str, Any] | None = None) -> int:
    if version_json:
        major = int(((version_json.get("javaVersion") or {}).get("majorVersion") or 0))
        if major:
            return major
    ver = (mc_version or "").strip()
    m = re.match(r"^1\.(\d+)(?:\.(\d+))?", ver)
    if m:
        minor = int(m.group(1))
        patch = int(m.group(2) or 0)
        if minor <= 16:
            return 8
        if minor == 17 or (minor == 18 and patch == 0):
            return 16 if (minor, patch) == (17, 0) else 17
        if minor <= 20 and patch <= 4:
            return 17
        return 21
    # Новые схемы версий (например, 26.1)
    return 21


def pick_java(items: list[dict[str, Any]], required_major: int) -> dict[str, Any] | None:
    exact = [x for x in items if x["major"] == required_major]
    if exact:
        return exact[0]
    higher = [x for x in items if x["major"] > required_major]
    if higher:
        return sorted(higher, key=lambda x: x["major"])[0]
    return None


def ensure_java(
    runtimes_dir: Path,
    required_major: int,
    custom_path: str = "",
    auto_download: bool = True,
    task_id: str | None = None,
    tasks: Any = None,
    force: bool = False,
) -> dict[str, Any]:
    """Возвращает словарь с java_path и javaw_path; при необходимости скачивает JRE."""
    from .tasks import TaskManager

    tasks = tasks or TaskManager()
    if custom_path:
        info = probe_java(custom_path)
        if not info:
            raise RuntimeError(f"Выбранная Java не найдена или не работает: {custom_path}")
        if info["major"] < required_major:
            raise RuntimeError(f"Нужна Java {required_major}+, а выбрана Java {info['major']} ({info['version']}). Исправьте путь в настройках инстанса.")
        info = dict(info, source="custom")
        return info

    items = detect_java(runtimes_dir, force=False)
    exact = [x for x in items if x["major"] == required_major and x.get("source") == "launcher"]
    if exact:
        return exact[0]
    exact = [x for x in items if x["major"] == required_major]
    if exact:
        return exact[0]

    if auto_download:
        if task_id:
            tasks.update(task_id, message=f"Поиск Java {required_major}…")
        downloaded = _download_jre(required_major, runtimes_dir, task_id, tasks)
        info = probe_java(downloaded)
        if not info:
            raise RuntimeError("Скачанная Java не работает")
        detect_java(runtimes_dir, force=True)
        return dict(info, source="launcher")

    higher = pick_java([x for x in items if x["major"] >= required_major], required_major)
    if higher:
        return higher
    raise RuntimeError(
        f"Не найдена Java {required_major}+. Установите Java {required_major} или включите автозагрузку Java в настройках."
    )
