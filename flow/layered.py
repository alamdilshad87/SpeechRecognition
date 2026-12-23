"""A small always-on-top window with true per-pixel transparency (Windows layered window).

Clicks pass through it and it never takes focus. Create and use it on the Tk thread,
whose message loop also serves this window.
"""
import ctypes
from ctypes import wintypes

import numpy as np

_user = ctypes.WinDLL("user32", use_last_error=True)
_gdi = ctypes.WinDLL("gdi32", use_last_error=True)

_EX = 0x00080000 | 0x00000008 | 0x00000080 | 0x08000000 | 0x00000020
#     LAYERED      TOPMOST      TOOLWINDOW   NOACTIVATE   TRANSPARENT (click-through)


class _BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte),
                ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]


class _BMI(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("comp", wintypes.DWORD),
                ("image", wintypes.DWORD), ("xppm", wintypes.LONG), ("yppm", wintypes.LONG),
                ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


class _MONITOR(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


for _fn, _res, _args in (
    (_user.CreateWindowExW, wintypes.HWND, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
     wintypes.DWORD, *[ctypes.c_int] * 4, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE,
     wintypes.LPVOID]),
    (_user.UpdateLayeredWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.LPVOID,
     wintypes.LPVOID, wintypes.HDC, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]),
    (_user.ShowWindow, wintypes.BOOL, [wintypes.HWND, ctypes.c_int]),
    (_user.SetWindowPos, wintypes.BOOL, [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]),
    (_user.DestroyWindow, wintypes.BOOL, [wintypes.HWND]),
    (_user.GetForegroundWindow, wintypes.HWND, []),
    (_user.MonitorFromWindow, wintypes.HMONITOR, [wintypes.HWND, wintypes.DWORD]),
    (_user.GetMonitorInfoW, wintypes.BOOL, [wintypes.HMONITOR, wintypes.LPVOID]),
    (_gdi.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
    (_gdi.CreateDIBSection, wintypes.HBITMAP, [wintypes.HDC, wintypes.LPVOID, wintypes.UINT,
     ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]),
    (_gdi.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
    (_gdi.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]),
    (_gdi.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
):
    _fn.restype, _fn.argtypes = _res, _args


def make_dpi_aware():
    """Ask Windows for real pixels, so the pill is sharp on scaled screens."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001 - already set, or an old Windows
        pass


def active_screen():
    """((left, top, right, bottom) of the usable area, scale) of the screen in use."""
    mon = _user.MonitorFromWindow(_user.GetForegroundWindow(), 1)
    info = _MONITOR(size=ctypes.sizeof(_MONITOR))
    if not _user.GetMonitorInfoW(mon, ctypes.byref(info)):
        return (0, 0, _user.GetSystemMetrics(0), _user.GetSystemMetrics(1) - 48), 1.0
    dx, dy = wintypes.UINT(96), wintypes.UINT(96)
    try:
        ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(mon), 0, ctypes.byref(dx), ctypes.byref(dy))
    except Exception:  # noqa: BLE001
        pass
    r = info.work
    return (r.left, r.top, r.right, r.bottom), dx.value / 96


class LayeredWindow:
    def __init__(self):
        self.hwnd = _user.CreateWindowExW(_EX, "Static", "Flow", 0x80000000, 0, 0, 1, 1,
                                          None, None, None, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._dc = _gdi.CreateCompatibleDC(None)
        self._bmp = self._old = self._pixels = None
        self._size = (0, 0)
        self._visible = False

    def _resize(self, w, h):
        self._free_bitmap()
        bmi = _BMI(size=ctypes.sizeof(_BMI), w=w, h=-h, planes=1, bits=32)
        bits = ctypes.c_void_p()
        self._bmp = _gdi.CreateDIBSection(self._dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        self._old = _gdi.SelectObject(self._dc, self._bmp)
        buf = (ctypes.c_ubyte * (w * h * 4)).from_address(bits.value)
        self._pixels = np.frombuffer(buf, np.uint8).reshape(h, w, 4)
        self._size = (w, h)

    def _free_bitmap(self):
        if self._bmp:
            self._pixels = None
            _gdi.SelectObject(self._dc, self._old)
            _gdi.DeleteObject(self._bmp)
            self._bmp = None

    def show(self, image, x: int, y: int):
        """Show a PIL RGBA image with its top-left corner at x, y (screen pixels)."""
        if image.size != self._size:
            self._resize(*image.size)
        a = np.asarray(image, np.uint16)
        alpha = a[..., 3:4]
        self._pixels[..., :3] = (a[..., 2::-1] * alpha + 127) // 255  # RGBA -> premultiplied BGR
        self._pixels[..., 3:] = alpha
        pos, size, src = wintypes.POINT(x, y), wintypes.SIZE(*image.size), wintypes.POINT(0, 0)
        blend = _BLEND(0, 0, 255, 1)
        _user.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self._dc,
                                  ctypes.byref(src), 0, ctypes.byref(blend), 2)
        if not self._visible:
            _user.ShowWindow(self.hwnd, 8)  # show without activating
            self._visible = True

    def raise_(self):
        """Stay above other always-on-top windows (the taskbar, full-screen apps)."""
        _user.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0013)

    def hide(self):
        if self._visible:
            _user.ShowWindow(self.hwnd, 0)
            self._visible = False

    def close(self):
        self._free_bitmap()
        _gdi.DeleteDC(self._dc)
        _user.DestroyWindow(self.hwnd)
