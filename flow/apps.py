"""Which app is in front, by friendly name. Window titles are never stored."""
import ctypes
import re
from ctypes import wintypes

_NAMES = {
    "chrome": "Chrome", "msedge": "Edge", "brave": "Brave", "firefox": "Firefox", "opera": "Opera",
    "code": "VS Code", "cursor": "Cursor", "windowsterminal": "Terminal", "powershell": "PowerShell",
    "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
    "olk": "Outlook", "ms-teams": "Teams", "teams": "Teams", "slack": "Slack", "discord": "Discord",
    "telegram": "Telegram", "whatsapp": "WhatsApp", "whatsapp.root": "WhatsApp", "notepad": "Notepad",
    "notion": "Notion", "chatgpt": "ChatGPT", "explorer": "File Explorer",
    "applicationframehost": "Windows app",
}
_BROWSERS = {"Chrome", "Edge", "Brave", "Firefox", "Opera"}
_CHAT = {"WhatsApp", "Telegram", "Discord", "Slack", "Teams", "Messenger", "Instagram"}
_SITES = re.compile(r"\b(WhatsApp|Telegram|Discord|Slack|Messenger|Instagram)\b", re.I)


def app_name(exe: str, title: str = "") -> str:
    stem = re.split(r"[\\/]", exe or "")[-1]
    stem = re.sub(r"\.exe$", "", stem, flags=re.I)
    if not stem:
        return ""
    name = _NAMES.get(stem.lower(), stem[:1].upper() + stem[1:])
    if name in _BROWSERS:
        m = _SITES.search(title or "")
        if m:
            return next(c for c in _CHAT if c.lower() == m.group(1).lower())
    return name


def is_chat(name: str) -> bool:
    return name in _CHAT


def foreground_app() -> str:
    """Friendly name of the app in front, or '' if Windows won't say."""
    try:
        user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
        kernel.OpenProcess.restype = wintypes.HANDLE
        user.GetForegroundWindow.restype = wintypes.HWND
        hwnd = wintypes.HWND(user.GetForegroundWindow())
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        title = ctypes.create_unicode_buffer(300)
        user.GetWindowTextW(hwnd, title, 300)
        h = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            ok = kernel.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(size))
        finally:
            kernel.CloseHandle(wintypes.HANDLE(h))
        return app_name(buf.value if ok else "", title.value)
    except Exception:  # noqa: BLE001 - only a label; never stop a dictation for it
        return ""
