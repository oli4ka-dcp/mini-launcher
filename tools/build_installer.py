#!/usr/bin/env python3
"""Сборка установщика Мини-Лаунчера через Inno Setup 6."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def find_iscc() -> Path:
    env = os.environ.get("INNO_SETUP_ISCC", "").strip()
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.append(Path(local) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        if base:
            candidates.append(Path(base) / "Inno Setup 6" / "ISCC.exe")
    for path in candidates:
        if path.is_file():
            return path
    raise SystemExit(
        "Не найден ISCC.exe (Inno Setup 6). Установите Inno Setup 6 или задайте переменную "
        "INNO_SETUP_ISCC со ссылкой на ISCC.exe."
    )


def build_installer(version: str) -> tuple[Path, str, int]:
    iscc = find_iscc()
    iss = ROOT / "installer" / "MiniLauncher.iss"
    if not iss.is_file():
        raise SystemExit(f"Не найден скрипт установщика: {iss}")
    exe = ROOT / "dist" / "MiniLauncher.exe"
    if not exe.is_file():
        raise SystemExit("Нет dist\\MiniLauncher.exe — сначала соберите PyInstaller.")
    release_dir = ROOT / "release"
    release_dir.mkdir(exist_ok=True)
    cmd = [str(iscc), "/Q", f"/DAppVersion={version}", str(iss)]
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        raise SystemExit(f"Inno Setup завершился с ошибкой (код {proc.returncode})")
    setup = release_dir / f"MiniLauncher-Setup-{version}.exe"
    if not setup.is_file():
        raise SystemExit(f"Установщик не создан: {setup}")
    landing_downloads = ROOT / "support" / "landing" / "downloads"
    landing_downloads.mkdir(parents=True, exist_ok=True)
    shutil.copy2(setup, landing_downloads / "MiniLauncher-Setup.exe")
    docs_downloads = ROOT / "docs" / "downloads"
    if docs_downloads.is_dir():
        shutil.copy2(setup, docs_downloads / "MiniLauncher-Setup.exe")
    data = setup.read_bytes()
    return setup, hashlib.sha256(data).hexdigest(), len(data)


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from app import __version__

    setup, sha, size = build_installer(__version__)
    print(f"Установщик: {setup} ({size} байт)")
    print(f"SHA-256: {sha}")
    print(f"Копия для лендинга: {ROOT / 'support' / 'landing' / 'downloads' / 'MiniLauncher-Setup.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
