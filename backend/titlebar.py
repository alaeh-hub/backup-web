"""The native window's title bar follows the app: black in dark mode (the default), the app's off-white in light mode.

Windows 11 takes exact caption, text and border colours (DWM attributes 34 to 36); Windows 10 only knows light or dark
(attribute 20, or 19 before build 18985), which already gives a near-black bar. Anywhere else this does nothing.
"""
import ctypes
import os
import sys

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def colorref(hex_rgb):
    """'#rrggbb' as a Windows COLORREF (0x00bbggrr)."""
    h = hex_rgb.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


# The same colours as the app's tokens (frontend/src/tokens.css): paper, ink and rule, per mode.
LOOK = {
    "dark": {"dark": 1, "caption": "#000000", "text": "#f9f9f9", "border": "#1c1c1c"},
    "light": {"dark": 0, "caption": "#fbfaf5", "text": "#1d1c18", "border": "#d9d7cf"},
}


def attributes(mode):
    """[(attribute, value)] to set for a mode; an unknown mode is treated as dark, the app's default."""
    look = LOOK.get(mode, LOOK["dark"])
    return [(DWMWA_USE_IMMERSIVE_DARK_MODE, look["dark"]),
            (DWMWA_CAPTION_COLOR, colorref(look["caption"])),
            (DWMWA_TEXT_COLOR, colorref(look["text"])),
            (DWMWA_BORDER_COLOR, colorref(look["border"]))]


def find_window(title):
    """The handle of this process's top-level window with this title, or None."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    found = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        owner = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid:
            n = user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, n + 1)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def apply(hwnd, mode):
    """Colour the title bar of `hwnd`. Never raises: an older Windows simply keeps its own bar."""
    if not hwnd or sys.platform != "win32":
        return False
    try:
        dwm = ctypes.windll.dwmapi
        ok = False
        for attr, value in attributes(mode):
            v = ctypes.c_int(value)
            res = dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
            if attr == DWMWA_USE_IMMERSIVE_DARK_MODE and res != 0:          # Windows 10 before build 18985
                dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, ctypes.byref(v), ctypes.sizeof(v))
            ok = ok or res == 0
        return ok
    except (AttributeError, OSError):
        return False
