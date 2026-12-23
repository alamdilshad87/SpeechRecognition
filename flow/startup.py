"""Start Flow when Windows starts (the current user's Run list, off unless asked for)."""
import sys
import winreg
from pathlib import Path

_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "FlowDictation"


def command() -> str:
    exe = Path(sys.executable)
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{exe.with_name("pythonw.exe")}" "{main}"'


def is_enabled(name: str = NAME) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY) as k:
            return winreg.QueryValueEx(k, name)[0] == command()
    except OSError:
        return False


def set_enabled(on: bool, name: str = NAME):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _KEY) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
