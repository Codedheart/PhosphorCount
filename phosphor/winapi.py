"""Thin Windows helpers (ctypes, user32 and gdi32 only). Everything is a no-op off Windows.

Only our OWN windows are touched: their styles, position and capture visibility. Phosphor Count
never opens the game's process, reads its memory or sends it anything. With "Mark channels in the
game's menu" turned on (it's off by default) Eyes takes pictures of the game's window, the same way
a screen recorder does, to find the channel menu.
"""
from __future__ import annotations

import sys

IS_WIN = sys.platform == "win32"

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_APPWINDOW = 0x00040000
    WDA_NONE = 0x0
    WDA_EXCLUDEFROMCAPTURE = 0x11

    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    H, I, U = wintypes.HWND, ctypes.c_int, wintypes.UINT
    for _name, _args, _res in (
        ("GetAncestor", [H, U], H),
        ("SetWindowDisplayAffinity", [H, wintypes.DWORD], wintypes.BOOL),
        ("SetForegroundWindow", [H], wintypes.BOOL),
        ("GetSystemMetrics", [I], I),
        ("MonitorFromWindow", [H, wintypes.DWORD], wintypes.HMONITOR),
        ("GetForegroundWindow", [], H),
        ("GetWindowTextW", [H, wintypes.LPWSTR, I], I),
        ("GetClassNameW", [H, wintypes.LPWSTR, I], I),
        ("IsIconic", [H], wintypes.BOOL),
        ("GetClientRect", [H, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
        ("ClientToScreen", [H, ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
        ("GetDC", [H], wintypes.HDC),
        ("ReleaseDC", [H, wintypes.HDC], I),
    ):
        _f = getattr(user32, _name)
        _f.argtypes, _f.restype = _args, _res

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL


def set_dpi_aware() -> None:
    """Crisp text on 125% / 150% displays; fonts are sized in points so they scale."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen() -> tuple[int, int, int, int] | None:
    """(left, top, width, height) spanning all monitors."""
    if not IS_WIN:
        return None
    g = user32.GetSystemMetrics
    return g(76), g(77), g(78), g(79)


def _top(hwnd_from_tk: int) -> int:
    # Tk's winfo_id is a child; the real top-level is its root ancestor
    return user32.GetAncestor(hwnd_from_tk, 2) or hwnd_from_tk  # GA_ROOT


def work_area(tk_hwnd: int) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) of the usable area of the monitor our window is on."""
    if not IS_WIN:
        return None
    mon = user32.MonitorFromWindow(_top(tk_hwnd), 2)  # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return None
    r = mi.rcWork
    return r.left, r.top, r.right, r.bottom


def foreground(tk_hwnd: int) -> None:
    if IS_WIN:
        user32.SetForegroundWindow(_top(tk_hwnd))


def set_overlay_styles(tk_hwnd: int, can_focus: bool = False) -> None:
    """No taskbar button and, normally, clicks never steal focus from the game.
    ``can_focus`` lifts that while the channel number is being typed."""
    if not IS_WIN:
        return
    h = _top(tk_hwnd)
    ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE)
    ex |= WS_EX_TOOLWINDOW | WS_EX_LAYERED
    ex &= ~(WS_EX_APPWINDOW | WS_EX_TRANSPARENT)
    if can_focus:
        ex &= ~WS_EX_NOACTIVATE
    else:
        ex |= WS_EX_NOACTIVATE
    user32.SetWindowLongPtrW(h, GWL_EXSTYLE, ex)


def exclude_from_capture(tk_hwnd: int, on: bool) -> bool:
    """Hide our window from screen capture / streams (Win10 2004+)."""
    if not IS_WIN:
        return False
    return bool(user32.SetWindowDisplayAffinity(_top(tk_hwnd), WDA_EXCLUDEFROMCAPTURE if on else WDA_NONE))


def add_private_font(path: str) -> bool:
    """Make a bundled .ttf available to this process only (no install)."""
    if not IS_WIN:
        return False
    try:
        return ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0) > 0  # FR_PRIVATE
    except Exception:
        return False


def set_ghost_styles(tk_hwnd: int) -> None:
    """For a window that's only there to be looked at: every click goes through to the game."""
    if not IS_WIN:
        return
    h = _top(tk_hwnd)
    ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE)
    ex |= WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
    user32.SetWindowLongPtrW(h, GWL_EXSTYLE, ex & ~WS_EX_APPWINDOW)


# ------------------------------------------------------------ looking at the game
# a browser tab or folder can have the game's name in its title too
NOT_THE_GAME = ("Chrome_WidgetWin", "MozillaWindowClass", "CabinetWClass", "ApplicationFrameWindow",
                "Notepad", "ConsoleWindowClass", "CASCADIA")

if IS_WIN:
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    for _name, _args, _res in (
        ("CreateCompatibleDC", [wintypes.HDC], wintypes.HDC),
        ("DeleteDC", [wintypes.HDC], wintypes.BOOL),
        ("CreateDIBSection", [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), U,
                              ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD], wintypes.HBITMAP),
        ("SelectObject", [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ),
        ("DeleteObject", [wintypes.HGDIOBJ], wintypes.BOOL),
        ("GdiFlush", [], wintypes.BOOL),
        ("BitBlt", [wintypes.HDC, I, I, I, I, wintypes.HDC, I, I, wintypes.DWORD], wintypes.BOOL),
    ):
        _f = getattr(gdi32, _name)
        _f.argtypes, _f.restype = _args, _res


class Eyes:
    """What chanmenu.Watcher needs: where the game is, and a picture of a part of the screen."""

    def __init__(self, titles) -> None:
        self.titles = [t.lower() for t in titles if isinstance(t, str) and t]

    def game(self) -> tuple[int, int, int, int] | None:
        """(left, top, width, height) of the game's picture, only while its window is in front."""
        if not IS_WIN:
            return None
        h = user32.GetForegroundWindow()
        if not h or user32.IsIconic(h):
            return None
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(h, buf, 256)
        title = buf.value.lower()
        if not any(t in title for t in self.titles):
            return None
        user32.GetClassNameW(h, buf, 256)
        if buf.value.startswith(NOT_THE_GAME):
            return None
        rc, pt = wintypes.RECT(), wintypes.POINT(0, 0)
        if not user32.GetClientRect(h, ctypes.byref(rc)) or not user32.ClientToScreen(h, ctypes.byref(pt)):
            return None
        return (pt.x, pt.y, rc.right, rc.bottom) if rc.right > 0 and rc.bottom > 0 else None

    def grab(self, x: int, y: int, w: int, h: int):
        """A chanmenu.Picture of this part of the screen, or None."""
        from .chanmenu import Picture
        if not IS_WIN or w <= 0 or h <= 0:
            return None
        screen = user32.GetDC(None)
        if not screen:
            return None
        mem = bmp = old = None
        try:
            mem = gdi32.CreateCompatibleDC(screen)
            head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            bmp = gdi32.CreateDIBSection(screen, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
            if not mem or not bmp or not bits.value:
                return None
            old = gdi32.SelectObject(mem, bmp)
            if not gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020):    # SRCCOPY
                return None
            gdi32.GdiFlush()
            return Picture(ctypes.string_at(bits.value, w * h * 4), w, h)
        finally:
            if old:
                gdi32.SelectObject(mem, old)
            if bmp:
                gdi32.DeleteObject(bmp)
            if mem:
                gdi32.DeleteDC(mem)
            user32.ReleaseDC(None, screen)
