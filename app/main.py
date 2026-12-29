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
from app.util import file_lock  # noqa: E402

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


def _resolve_hwnd(target) -> int:
    """HWND своего окна: по объекту окна, по числовому дескриптору или по заголовку своего процесса."""
    if isinstance(target, int):
        return target
    try:
        native = getattr(target, "native", None)
        if native is not None and hasattr(native, "Handle"):
            return int(native.Handle.ToInt32())
    except Exception:
        pass
    title = str(target or APP_TITLE)
    owner = os.getpid()
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found: list[int] = []
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def _cb(h, _lp):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == owner:
                n = user32.GetWindowTextLengthW(h)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(h, buf, n + 1)
                if buf.value == title:
                    found.append(int(h))
            return True

        user32.EnumWindows(EnumProc(_cb), 0)
        if found:
            return found[0]
    except Exception:
        pass
    try:
        return int(ctypes.windll.user32.FindWindowW(None, title))
    except Exception:
        return 0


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


def _center_window(target) -> None:
    """Финальное центрирование уже созданного окна по рабочей области его монитора."""
    try:
        user32 = ctypes.windll.user32
        hwnd = _resolve_hwnd(target)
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


_custom_wndproc = None
_orig_wndproc = None


def _install_border_resize(target) -> None:
    """Рамка без системного заголовка: возвращаем изменение размера за края окна."""
    global _custom_wndproc, _orig_wndproc
    if _custom_wndproc is not None:
        return
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = _resolve_hwnd(target)
        if not hwnd:
            return
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        user32.GetWindowLongPtrW.restype = ctypes.c_void_p
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.CallWindowProcW.restype = ctypes.c_ssize_t
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
        user32.IsZoomed.argtypes = [ctypes.c_void_p]
        user32.IsZoomed.restype = wintypes.BOOL
        GWL_STYLE = -16
        GWLP_WNDPROC = -4
        WS_THICKFRAME = 0x00040000
        SWP_FRAMECHANGED = 0x0020
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        WM_NCHITTEST = 0x0084
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE) or 0)
        if not (style & WS_THICKFRAME):
            user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | WS_THICKFRAME)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)

        def _proc(h, msg, wparam, lparam):
            try:
                if msg == WM_NCHITTEST and not user32.IsZoomed(h):
                    x = ctypes.c_short(int(lparam) & 0xFFFF).value
                    y = ctypes.c_short((int(lparam) >> 16) & 0xFFFF).value
                    rect = _RECT()
                    if user32.GetWindowRect(h, ctypes.byref(rect)):
                        border = max(5, int(round(6 * _dpi_scale())))
                        left = x - rect.left
                        right = rect.right - x
                        top = y - rect.top
                        bottom = rect.bottom - y
                        on_l = left < border
                        on_r = right <= border
                        on_t = top < border
                        on_b = bottom <= border
                        if on_t and on_l:
                            return 13
                        if on_t and on_r:
                            return 14
                        if on_b and on_l:
                            return 16
                        if on_b and on_r:
                            return 17
                        if on_l:
                            return 10
                        if on_r:
                            return 11
                        if on_t:
                            return 12
                        if on_b:
                            return 15
            except Exception:
                pass
            return user32.CallWindowProcW(_orig_wndproc, h, msg, wparam, lparam)

        _custom_wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)(_proc)
        _orig_wndproc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(_custom_wndproc, ctypes.c_void_p))
    except Exception:
        pass


def _apply_window_style(target) -> None:
    """Тёмный заголовок окна и иконка для нативного окна Windows."""
    try:
        user32 = ctypes.windll.user32
        hwnd = _resolve_hwnd(target)
        if not hwnd:
            return
        try:
            dwmapi = ctypes.windll.dwmapi
            value = ctypes.c_int(1)
            for attr in (20, 19):
                dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
            round_pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_pref), ctypes.sizeof(round_pref))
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



def _window_profile(api: Api):
    """Отдельный профиль WebView2 на каждое окно, чтобы можно было открыть несколько лаунчеров."""
    runtime = api._store.data_dir / "runtime"
    for idx in range(1, 16):
        lock = file_lock(runtime / f"webview-{idx}.lock", timeout=0)
        try:
            lock.__enter__()
        except TimeoutError:
            continue
        name = "webview" if idx == 1 else f"webview-{idx}"
        folder = api._store.data_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder, lock
    folder = api._store.data_dir / f"webview-{os.getpid()}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder, None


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
    window_w, window_h = 846, 518
    start_pos = _centered_initial_position(window_w, window_h)
    window = webview.create_window(
        APP_TITLE,
        url=f"{index}?theme={startup_theme}",
        js_api=api,
        width=window_w,
        height=window_h,
        x=start_pos[0] if start_pos else None,
        y=start_pos[1] if start_pos else None,
        min_size=(846, 518),
        resizable=True,
        frameless=True,
        easy_drag=False,
        shadow=True,
        background_color=startup_bg,
        text_select=True,
        zoomable=False,
        confirm_close=False,
    )
    api.attach_window(window)

    def on_shown() -> None:
        _apply_window_style(window)
        _install_border_resize(window)
        _center_window(window)

    def on_closing() -> None:
        api.shutdown()

    try:
        window.events.shown += on_shown
        window.events.closing += on_closing
    except Exception:
        pass

    debug = os.environ.get("MINI_LAUNCHER_DEBUG", "") == "1"
    storage, profile_lock = _window_profile(api)
    try:
        webview.start(
            gui="edgechromium",
            debug=debug,
            http_port=_local_http_port(),
            private_mode=False,
            storage_path=str(storage),
            icon=str(icon) if icon.is_file() else None,
        )
    finally:
        if profile_lock is not None:
            try:
                profile_lock.__exit__(None, None, None)
            except Exception:
                pass
    api.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
