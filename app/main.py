"""Точка входа Мини-Лаунчера."""
from __future__ import annotations

import ctypes
import os
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import webview  # noqa: E402

from app.api import Api  # noqa: E402

APP_TITLE = "Мини-Лаунчер"

THEME_BACKGROUNDS = {
    "cream": "#fdf9f3",
    "graphite": "#080d16",
    "night": "#090912",
    "forest": "#07110d",
    "sunset": "#120a12",
    "neon": "#060711",
}


def _startup_theme(api: Api) -> tuple[str, str]:
    """Тема из сохранённых настроек и цвет фона окна до загрузки интерфейса."""
    theme = str((api._store.settings or {}).get("theme") or "cream").strip().lower()
    if theme not in THEME_BACKGROUNDS:
        theme = "cream"
    return theme, THEME_BACKGROUNDS[theme]

SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
    ]


def _primary_work_area() -> tuple[int, int, int, int] | None:
    """Рабочая область основного монитора в физических пикселях (без панели задач)."""
    try:
        rect = _RECT()
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    except Exception:
        pass
    return None


def _dpi_scale() -> float:
    try:
        user32 = ctypes.windll.user32
        dpi = int(user32.GetDpiForSystem()) if hasattr(user32, "GetDpiForSystem") else 96
        return max(dpi, 96) / 96.0
    except Exception:
        return 1.0


def _centered_initial_position(width: int, height: int) -> tuple[int, int] | None:
    """Логические координаты для pywebview, чтобы окно сразу появилось по центру."""
    area = _primary_work_area()
    if not area:
        return None
    left, top, avail_w, avail_h = area
    scale = _dpi_scale()
    x = left + max(0, avail_w - int(round(width * scale))) // 2
    y = top + max(0, avail_h - int(round(height * scale))) // 2
    return int(round(x / scale)), int(round(y / scale))


def _center_window(title: str) -> None:
    """Финальное центрирование уже созданного окна по рабочей области его монитора."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        rect = _RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return
        win_w = rect.right - rect.left
        win_h = rect.bottom - rect.top
        work = None
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if hmon:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                work = (info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom)
        if work is None:
            area = _primary_work_area()
            if not area:
                return
            left, top, avail_w, avail_h = area
            work = (left, top, left + avail_w, top + avail_h)
        left, top, right, bottom = work
        x = left + max(0, (right - left) - win_w) // 2
        y = top + max(0, (bottom - top) - win_h) // 2
        user32.SetWindowPos(hwnd, 0, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    except Exception:
        pass


def resource_dir() -> Path:
    if getattr(sys, "_MEIPASS", None):
        return Path(getattr(sys, "_MEIPASS"))
    return ROOT


def _local_http_port() -> int:
    override = os.environ.get("MINI_LAUNCHER_HTTP_PORT", "").strip()
    if override.isdigit() and 1 <= int(override) <= 65535:
        return int(override)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _apply_window_style(title: str) -> None:
    """Тёмный заголовок окна и иконка для нативного окна Windows."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        try:
            dwmapi = ctypes.windll.dwmapi
            value = ctypes.c_int(1)
            for attr in (20, 19):
                dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
        except Exception:
            pass
        icon_path = resource_dir() / "web" / "assets" / "icon.ico"
        if icon_path.is_file():
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            LR_DEFAULTSIZE = 0x0040
            hicon = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if hicon:
                WM_SETICON = 0x0080
                user32.SendMessageW(hwnd, WM_SETICON, 1, hicon)
                user32.SendMessageW(hwnd, WM_SETICON, 0, hicon)
    except Exception:
        pass


def main() -> int:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    api = Api()
    index = resource_dir() / "web" / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"Не найден интерфейс: {index}")
    startup_theme, startup_bg = _startup_theme(api)

    icon = resource_dir() / "web" / "assets" / "icon.ico"
    window_w, window_h = 860, 580
    start_pos = _centered_initial_position(window_w, window_h)
    window = webview.create_window(
        APP_TITLE,
        url=f"{index}?theme={startup_theme}",
        js_api=api,
        width=window_w,
        height=window_h,
        x=start_pos[0] if start_pos else None,
        y=start_pos[1] if start_pos else None,
        min_size=(740, 500),
        resizable=True,
        background_color=startup_bg,
        text_select=True,
        zoomable=False,
        confirm_close=False,
    )
    api.attach_window(window)

    def on_shown() -> None:
        _apply_window_style(APP_TITLE)
        _center_window(APP_TITLE)

    def on_closing() -> None:
        api.shutdown()

    try:
        window.events.shown += on_shown
        window.events.closing += on_closing
    except Exception:
        pass

    debug = os.environ.get("MINI_LAUNCHER_DEBUG", "") == "1"
    storage = api._store.data_dir / "webview"
    storage.mkdir(parents=True, exist_ok=True)
    webview.start(
        gui="edgechromium",
        debug=debug,
        http_port=_local_http_port(),
        private_mode=False,
        storage_path=str(storage),
        icon=str(icon) if icon.is_file() else None,
    )
    api.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
