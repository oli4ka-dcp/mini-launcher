#!/usr/bin/env python3
"""Сборка/публикация текущей версии Мини-Лаунчера в лендинг и release-пакет.

Запуск после `python -m PyInstaller --noconfirm --clean MiniLauncher.spec`:
    python tools/make_release.py
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    from app import __version__
    from app.changelog import RELEASES
    from build_installer import build_installer

    version = __version__
    entry = next((e for e in RELEASES if str(e.get("version")) == version), None)
    if entry is None:
        raise SystemExit(f"В app/changelog.py нет записи для версии {version}")
    built = ROOT / "dist" / "MiniLauncher.exe"
    if not built.is_file():
        raise SystemExit("Нет dist\\MiniLauncher.exe — сначала соберите PyInstaller.")
    landing = ROOT / "support" / "landing"
    manifest_path = landing / "updates" / "latest.json"
    previous_version = ""
    if manifest_path.is_file():
        try:
            previous_version = str(json.loads(manifest_path.read_text(encoding="utf-8")).get("version") or "")
        except Exception:
            previous_version = ""

    old_exe = ROOT / "dist" / "Мини-Лаунчер.exe"
    if old_exe.is_file() and previous_version and previous_version != version:
        backup = ROOT / "dist" / f"Мини-Лаунчер-{previous_version}.exe"
        if not backup.exists():
            shutil.copy2(old_exe, backup)
    shutil.copy2(built, old_exe)
    shutil.copy2(built, landing / "downloads" / "MiniLauncher.exe")
    data = old_exe.read_bytes()
    sha = hashlib.sha256(data).hexdigest()

    # Версии на лендинге
    def replace_landing_version(path: Path, patterns: list[str]) -> None:
        text = path.read_text(encoding="utf-8")
        if previous_version and previous_version != version:
            text = text.replace(previous_version, version)
        for pat in patterns:
            text = re.sub(pat, lambda m: m.group(1) + version + m.group(2), text)
        path.write_text(text, encoding="utf-8")

    replace_landing_version(landing / "config.js", [r'(version:\s*")[^"]+(")'])
    replace_landing_version(landing / "landing.js", [r"(c\.version \|\| ')[^']+(')"])
    replace_landing_version(landing / "index.html", [])

    changes = [str(x) for x in entry.get("changes", [])]
    title = entry.get("title") or "Что нового"
    notes = f"Мини-Лаунчер {version}:\n" + "\n".join(f"• {x}" for x in changes)

    rel = ROOT / "release"
    rel.mkdir(exist_ok=True)
    zip_path = rel / f"MiniLauncher-{version}-win64.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(old_exe, arcname="Мини-Лаунчер.exe")
    zip_data = zip_path.read_bytes()
    zip_sha = hashlib.sha256(zip_data).hexdigest()

    # Установщик Inno Setup (также копируется в support/landing/downloads и docs/downloads)
    setup_path, setup_sha, setup_size = build_installer(version)

    manifest = {
        "version": version,
        "min_version": "3.8.0",
        "url": "../downloads/MiniLauncher.exe",
        "sha256": sha,
        "size": len(data),
        "installer_url": "../downloads/MiniLauncher-Setup.exe",
        "installer_sha256": setup_sha,
        "installer_size": setup_size,
        "title": title,
        "release_date": entry.get("date") or date.today().isoformat(),
        "changes": changes,
        "notes": notes,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sums = (
        f"{zip_sha}  {zip_path.name}\n"
        f"{setup_sha}  {setup_path.name}\n"
    )
    sums_path = rel / "SHA256SUMS.txt"
    sums_path.write_text(sums, encoding="utf-8")
    docs_downloads = ROOT / "docs" / "downloads"
    if docs_downloads.is_dir():
        (docs_downloads / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")

    notes_md = rel / f"GitHub-релиз-{version}.md"
    notes_md.write_text(
        f"# Мини-Лаунчер {version}\n\n## Что нового\n"
        + "\n".join(f"- {x}" for x in changes)
        + "\n\n## Файлы\n"
        + f"- `{setup_path.name}` — установщик для Windows 10/11 (рекомендуется)\n"
        + f"  - SHA-256: `{setup_sha}`\n"
        + f"  - Размер: {setup_size} байт\n"
        + f"- `{zip_path.name}` — портативная версия (один EXE, без установки)\n"
        + f"  - SHA-256: `{zip_sha}`\n"
        + f"  - Размер: {zip_path.stat().st_size} байт\n"
        + f"- `SHA256SUMS.txt` — контрольные суммы файлов релиза\n",
        encoding="utf-8",
    )
    print(f"Версия: {version}")
    print(f"EXE: {old_exe} ({len(data)} байт)")
    print(f"SHA-256 EXE: {sha}")
    print(f"Установщик: {setup_path} ({setup_size} байт)")
    print(f"SHA-256 установщика: {setup_sha}")
    print(f"Манифест: {manifest_path}")
    print(f"Release: {zip_path}")
    print(f"Заметки: {notes_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
