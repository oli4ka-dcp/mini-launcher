"""Проверка обновлений лаунчера и безопасное самообновление EXE на Windows."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .changelog import public_history
from .store import DEFAULT_SETTINGS
from .tasks import TaskCancelled, TaskManager

USER_AGENT = f"MiniLauncher/{__version__} updater"
ALLOWED_HTTP_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_TIMEOUT = 8
PYINSTALLER_ENV_VARS = {
    "_MEIPASS",
    "_MEIPASS2",
    "_PYI_APPLICATION_HOME_DIR",
    "_PYI_ARCHIVE_FILE",
    "_PYI_PARENT_PROCESS_LEVEL",
    "_PYI_SPLASH_IPC",
}


def parse_version(value: Any) -> tuple[int, ...]:
    parts = [int(x) for x in re.findall(r"\d+", str(value or ""))[:4]]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _allowed_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme == "https" and parsed.hostname:
        return True
    if parsed.scheme == "http" and (parsed.hostname or "").lower() in ALLOWED_HTTP_HOSTS:
        return True
    return False


def _display_error(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return f"нет связи ({exc.reason})"
    if isinstance(exc, TimeoutError):
        return "истекло время ожидания"
    return str(exc)[:300] or exc.__class__.__name__


class Updater:
    def __init__(self, store: Any, tasks: TaskManager) -> None:
        self.store = store
        self.tasks = tasks
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = None
        self._cache_at = 0.0
        self._pending: dict[str, Any] | None = None
        self._pending_lock = threading.Lock()

    # ------------------------------------------------------------------ manifest
    def manifest_url(self) -> str:
        env = os.environ.get("MINI_LAUNCHER_UPDATE_URL", "").strip()
        if env:
            return env
        value = str((self.store.settings or {}).get("update_url") or "").strip()
        return value or str(DEFAULT_SETTINGS.get("update_url") or "").strip()

    def _fetch_manifest(self, url: str) -> dict[str, Any]:
        if not _allowed_url(url):
            raise RuntimeError("Ссылка на обновления должна начинаться с https:// (http:// разрешён только для localhost).")
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            raw = resp.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise RuntimeError("Манифест обновлений слишком большой")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError("Некорректный манифест обновлений")
        latest = str(data.get("version") or "").strip().lstrip("vV")
        if not latest or not parse_version(latest)[0]:
            raise RuntimeError("В манифесте не указана версия")
        asset = str(data.get("url") or "").strip()
        if not asset:
            raise RuntimeError("В манифесте не указана ссылка на файл")
        asset_url = urllib.parse.urljoin(url, asset)
        if not _allowed_url(asset_url):
            raise RuntimeError("Ссылка на файл обновления должна быть https:// (http:// только для localhost).")
        sha = str(data.get("sha256") or "").strip().lower()
        if sha and not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise RuntimeError("Некорректный SHA-256 в манифесте")
        changes_raw = data.get("changes")
        if isinstance(changes_raw, str):
            changes = [line.strip("•-* ").strip() for line in changes_raw.splitlines() if line.strip()]
        elif isinstance(changes_raw, list):
            changes = [str(x).strip() for x in changes_raw if str(x).strip()]
        else:
            changes = []
        changes = [x[:500] for x in changes[:30]]
        notes = str(data.get("notes") or "").strip()[:4000]
        if not changes and notes:
            changes = [line.strip("•-* ").strip() for line in notes.splitlines() if line.strip()][:30]
        return {
            "latest": latest,
            "url": asset_url,
            "sha256": sha,
            "size": int(data.get("size") or 0) if str(data.get("size") or "").isdigit() else 0,
            "notes": notes,
            "changes": changes,
            "title": str(data.get("title") or "Что нового").strip()[:160],
            "release_date": str(data.get("release_date") or "").strip()[:80],
            "min_version": str(data.get("min_version") or "").strip().lstrip("vV"),
        }

    def _history(self, manifest: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        entries: dict[str, dict[str, Any]] = {}
        for item in public_history(30):
            entries[item["version"]] = item
        if manifest:
            latest = manifest.get("latest") or ""
            if latest and (manifest.get("changes") or manifest.get("notes")):
                entries[latest] = {
                    "version": latest,
                    "date": manifest.get("release_date") or "",
                    "title": manifest.get("title") or "Что нового",
                    "changes": list(manifest.get("changes") or []),
                    "source": "manifest",
                }
        def sort_key(item: dict[str, Any]) -> tuple[int, ...]:
            return parse_version(item.get("version"))
        return sorted(entries.values(), key=sort_key, reverse=True)[:14]

    def check(self, force: bool = False) -> dict[str, Any]:
        current = __version__
        url = self.manifest_url()
        if not url:
            return {
                "configured": False,
                "available": False,
                "current": current,
                "latest": "",
                "notes": "",
                "changes": [],
                "title": "",
                "release_date": "",
                "url": "",
                "sha256": "",
                "size": 0,
                "reason": "not_configured",
                "history": self._history(),
            }
        now = time.time()
        with self._lock:
            if not force and self._cache is not None and now - self._cache_at < 300:
                return dict(self._cache)
        try:
            manifest = self._fetch_manifest(url)
            available = parse_version(manifest["latest"]) > parse_version(current)
            result = {
                "configured": True,
                "available": available,
                "current": current,
                "latest": manifest["latest"],
                "notes": manifest["notes"],
                "changes": manifest["changes"],
                "title": manifest["title"],
                "url": manifest["url"],
                "sha256": manifest["sha256"],
                "size": manifest["size"],
                "release_date": manifest["release_date"],
                "source": url,
                "checked_at": int(now),
                "error": "",
                "history": self._history(manifest),
            }
        except Exception as exc:  # noqa: BLE001
            result = {
                "configured": True,
                "available": False,
                "current": current,
                "latest": "",
                "notes": "",
                "changes": [],
                "title": "",
                "url": "",
                "sha256": "",
                "size": 0,
                "source": url,
                "checked_at": int(now),
                "error": _display_error(exc),
                "history": self._history(),
            }
        with self._lock:
            self._cache = dict(result)
            self._cache_at = now
        return result

    # ------------------------------------------------------------------ download
    def start_update_task(self) -> dict[str, Any]:
        if not getattr(sys, "frozen", False):
            raise RuntimeError("Самообновление доступно только в собранном EXE-файле лаунчера.")
        info = self.check(force=True)
        if not info.get("configured"):
            raise RuntimeError("Источник обновлений не настроен: укажите ссылку на latest.json в настройках.")
        if info.get("error"):
            raise RuntimeError(f"Не удалось проверить обновления: {info['error']}")
        if not info.get("available"):
            raise RuntimeError(f"Установлена последняя версия ({__version__}).")
        if not info.get("sha256"):
            raise RuntimeError("В манифесте обновления отсутствует SHA-256 — загрузка отменена для безопасности.")
        task = self.tasks.create("update", f"Обновление лаунчера {info['latest']}")
        tid = task["id"]
        thread = threading.Thread(target=self._download_worker, args=(tid, info), daemon=True)
        thread.start()
        return task

    def _download_worker(self, tid: str, info: dict[str, Any]) -> None:
        part: Path | None = None
        try:
            self.tasks.start(tid, f"Скачивание {info['latest']}…")
            latest = re.sub(r"[^0-9A-Za-z._-]", "_", info["latest"])[:40] or "update"
            updates_dir = self.store.data_dir / "updates" / latest
            updates_dir.mkdir(parents=True, exist_ok=True)
            target = updates_dir / "MiniLauncher.exe"
            part = updates_dir / "MiniLauncher.exe.part"
            if target.is_file() and _sha256_file(target).lower() == info["sha256"].lower():
                self.tasks.finish(tid, result=self._ready_result(info, target), message="Обновление уже скачано")
                with self._pending_lock:
                    self._pending = self._ready_result(info, target)
                return
            req = urllib.request.Request(info["url"], headers={"User-Agent": USER_AGENT})
            sha = hashlib.sha256()
            done = 0
            total = int(info.get("size") or 0)
            with urllib.request.urlopen(req, timeout=30) as resp, open(part, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or total or 0)
                while True:
                    self.tasks.check_cancelled(tid)
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if total:
                        self.tasks.update(
                            tid,
                            progress=min(0.98, done / total),
                            message=f"Скачивание {info['latest']}: {int(done * 100 / total)}%",
                        )
                    else:
                        self.tasks.update(tid, progress=min(0.95, done / max(total or 1, 1) / 20.0))
            if total and done != total and int(info.get("size") or 0):
                raise RuntimeError("Размер скачанного файла не совпал с ожидаемым")
            if sha.hexdigest().lower() != info["sha256"].lower():
                raise RuntimeError("Контрольная сумма SHA-256 не совпала — обновление отменено")
            os.replace(part, target)
            part = None
            result = self._ready_result(info, target)
            with self._pending_lock:
                self._pending = result
            self.tasks.finish(tid, result=result, message="Обновление скачано и проверено")
        except TaskCancelled:
            self.tasks.cancelled(tid)
        except Exception as exc:  # noqa: BLE001
            self.tasks.fail(tid, _display_error(exc))
        finally:
            if part is not None:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _ready_result(info: dict[str, Any], path: Path) -> dict[str, Any]:
        return {
            "version": info["latest"],
            "latest": info["latest"],
            "path": str(path),
            "sha256": info["sha256"],
            "size": int(info.get("size") or 0),
            "notes": info.get("notes") or "",
            "url": info.get("url") or "",
        }

    # ------------------------------------------------------------------ apply
    def apply_update(self) -> dict[str, Any]:
        if not getattr(sys, "frozen", False):
            raise RuntimeError("Самообновление доступно только в собранном EXE-файле лаунчера.")
        with self._pending_lock:
            pending = dict(self._pending) if self._pending else None
        if not pending:
            raise RuntimeError("Нет скачанного обновления. Сначала нажмите «Скачать и обновить».")
        new_path = Path(pending.get("path") or "")
        expected = str(pending.get("sha256") or "").lower()
        if not new_path.is_file():
            raise RuntimeError("Скачанный файл обновления не найден — скачайте обновление заново.")
        if not expected or _sha256_file(new_path).lower() != expected:
            raise RuntimeError("Файл обновления повреждён (SHA-256 не совпал).")
        exe = Path(sys.executable)
        if not exe.is_file():
            raise RuntimeError("Не удалось определить путь к текущему EXE.")
        if exe.resolve() == new_path.resolve():
            raise RuntimeError("Обновление уже применено.")
        script = self._helper_script(os.getpid(), exe, new_path, str(pending.get("version") or ""))
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        creationflags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        child_env = os.environ.copy()
        for key in list(child_env):
            if key.upper() in PYINSTALLER_ENV_VARS:
                child_env.pop(key, None)
        child_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
            creationflags=creationflags,
            close_fds=True,
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"ok": True, "version": pending.get("version") or "", "message": "Лаунчер закроется, обновит файл и запустится заново."}

    @staticmethod
    def _ps_quote(value: str) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    def _helper_script(self, pid: int, exe: Path, new_path: Path, version: str = "") -> str:
        bak = exe.with_name(exe.name + ".old")
        exe_q = self._ps_quote(str(exe))
        new_q = self._ps_quote(str(new_path))
        bak_q = self._ps_quote(str(bak))
        version_q = self._ps_quote(version)
        log = new_path.parent / "update.log"
        log_q = self._ps_quote(str(log))
        return f"""$ErrorActionPreference = 'Stop'
$pidToWait = {pid}
$exe = {exe_q}
$new = {new_q}
$bak = {bak_q}
$version = {version_q}
$log = {log_q}
foreach ($pyiName in @('_MEIPASS','_MEIPASS2','_PYI_APPLICATION_HOME_DIR','_PYI_ARCHIVE_FILE','_PYI_PARENT_PROCESS_LEVEL','_PYI_SPLASH_IPC')) {{
    Remove-Item -Path ("Env:" + $pyiName) -ErrorAction SilentlyContinue
}}
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
function Write-UpdateLog([string]$text) {{ try {{ Add-Content -LiteralPath $log -Value ("[" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + "] " + $text) -Encoding UTF8 }} catch {{ }} }}
function Start-LauncherOnce([string]$label) {{
    $p = Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe) -PassThru -ErrorAction Stop
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {{
        Start-Sleep -Milliseconds 400
        $proc = Get-Process -Id $p.Id -ErrorAction SilentlyContinue
        if (-not $proc) {{
            Write-UpdateLog ("Лаунчер завершился до открытия окна (" + $label + ")")
            return $false
        }}
        $candidates = @($proc)
        try {{
            Get-CimInstance Win32_Process -Filter ("ParentProcessId=" + $p.Id) -ErrorAction SilentlyContinue | ForEach-Object {{
                $childProc = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
                if ($childProc) {{ $candidates += $childProc }}
            }}
        }} catch {{ }}
        foreach ($cand in $candidates) {{
            $title = ''
            try {{ $title = [string]$cand.MainWindowTitle }} catch {{ }}
            if ($title -match '^(Error|Ошибка)$') {{
                Write-UpdateLog ("Ошибка запуска новой версии (" + $label + "): " + $title + ". Закрываю окно ошибки и повторяю")
                try {{
                    foreach ($c in $candidates) {{ Stop-Process -Id $c.Id -Force -ErrorAction SilentlyContinue }}
                }} catch {{ }}
                return $false
            }}
            if ($title) {{
                Write-UpdateLog ("Новый лаунчер запущен, PID " + $cand.Id + " (" + $label + ")")
                return $true
            }}
        }}
    }}
    $proc = Get-Process -Id $p.Id -ErrorAction SilentlyContinue
    if (-not $proc) {{
        Write-UpdateLog ("Лаунчер завершился во время запуска (" + $label + ")")
        return $false
    }}
    Write-UpdateLog ("Новый лаунчер запущен, PID " + $p.Id + " (" + $label + ", окно ещё загружается)")
    return $true
}}
Write-UpdateLog "Ожидание завершения лаунчера PID $pidToWait"
for ($i = 0; $i -lt 240; $i++) {{
    if (-not (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 250
}}
Start-Sleep -Milliseconds 500
$moved = $false
try {{
    if (Test-Path -LiteralPath $bak) {{ Remove-Item -LiteralPath $bak -Force }}
    Move-Item -LiteralPath $exe -Destination $bak -Force
    $moved = $true
    Write-UpdateLog "Старый EXE переименован в .old"
    Unblock-File -LiteralPath $new -ErrorAction SilentlyContinue
    Copy-Item -LiteralPath $new -Destination $exe -Force
    Write-UpdateLog "Новый EXE скопирован"
    Unblock-File -LiteralPath $exe -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 1200
    $startedOk = Start-LauncherOnce "попытка 1"
    if (-not $startedOk) {{
        Write-UpdateLog "Повторный запуск через 8 секунд"
        Start-Sleep -Seconds 8
        $startedOk = Start-LauncherOnce "попытка 2"
    }}
    if ($startedOk) {{
        if ($version) {{
            try {{
                $installDir = Split-Path -Parent $exe
                $uninstallRoot = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall'
                if (Test-Path -LiteralPath $uninstallRoot) {{
                    Get-ChildItem -LiteralPath $uninstallRoot -ErrorAction SilentlyContinue | ForEach-Object {{
                        $props = Get-ItemProperty -LiteralPath $_.PSPath -ErrorAction SilentlyContinue
                        $loc = [string]$props.InstallLocation
                        if ($loc) {{
                            try {{
                                $a = [IO.Path]::GetFullPath($loc.Trim()).TrimEnd('\\')
                                $b = [IO.Path]::GetFullPath($installDir).TrimEnd('\\')
                                if ($a.Equals($b, [StringComparison]::OrdinalIgnoreCase)) {{
                                    Set-ItemProperty -LiteralPath $_.PSPath -Name DisplayVersion -Value $version -ErrorAction SilentlyContinue
                                    Set-ItemProperty -LiteralPath $_.PSPath -Name DisplayIcon -Value ($exe + ',0') -ErrorAction SilentlyContinue
                                    Write-UpdateLog ("Обновлена версия в списке приложений: " + $version)
                                }}
                            }} catch {{ }}
                        }}
                    }}
                }}
            }} catch {{ Write-UpdateLog ("Не удалось обновить запись в списке приложений: " + $_.Exception.Message) }}
        }}
    }} else {{
        Write-UpdateLog "Новая версия не запустилась после двух попыток — восстанавливаю предыдущую"
        if (Test-Path -LiteralPath $exe) {{ Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue }}
        if (Test-Path -LiteralPath $bak) {{
            Move-Item -LiteralPath $bak -Destination $exe -Force
            Unblock-File -LiteralPath $exe -ErrorAction SilentlyContinue
            Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe) -ErrorAction SilentlyContinue
            Write-UpdateLog "Восстановлена предыдущая версия"
        }}
    }}
}} catch {{
    Write-UpdateLog ("Ошибка: " + $_.Exception.Message)
    try {{
        if ($moved) {{
            if (Test-Path -LiteralPath $exe) {{ Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue }}
            if (Test-Path -LiteralPath $bak) {{
                Move-Item -LiteralPath $bak -Destination $exe -Force
                Unblock-File -LiteralPath $exe -ErrorAction SilentlyContinue
                Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe) -ErrorAction SilentlyContinue
                Write-UpdateLog "Восстановлена предыдущая версия"
            }}
        }}
    }} catch {{ Write-UpdateLog ("Откат не удался: " + $_.Exception.Message) }}
}}
"""
