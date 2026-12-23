"""Only one Flow at a time: two would both answer the hotkey and paste twice."""
import ctypes
from ctypes import wintypes

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


class SingleInstance:
    def __init__(self, name: str = "FlowDictation"):
        self._h = _k32.CreateMutexW(None, False, f"Local\\{name}")
        self.first = bool(self._h) and ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def release(self):
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None
