"""Insert text into whatever app has focus, via clipboard paste."""
import ctypes
import threading
import time

import keyboard
import pyperclip

_MODIFIERS = ("ctrl", "alt", "shift", "windows")
MAX_TYPED = 400  # longer text is always pasted: typing it would be slow


def _has_non_text() -> bool:
    """True if the clipboard holds something other than text (a picture, files...)."""
    user = ctypes.windll.user32
    return user.CountClipboardFormats() > 0 and not user.IsClipboardFormatAvailable(13)


def _wait_for_release(max_s: float = 1.0):
    """A hotkey key still held would turn Ctrl+V into another shortcut (Win+V...)."""
    end = time.monotonic() + max_s
    while time.monotonic() < end and any(keyboard.is_pressed(k) for k in _MODIFIERS):
        time.sleep(0.02)


def _copy(text: str):
    for attempt in range(4):  # another app may be holding the clipboard for a moment
        try:
            return pyperclip.copy(text)
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(0.08)


def insert_text(text: str, restore_clipboard: bool = True, press_enter: bool = False):
    if not text and not press_enter:
        return
    _wait_for_release()
    if text:
        _insert(text, restore_clipboard)
    if press_enter:
        time.sleep(0.15)  # let the app take the text first
        keyboard.send("enter")


def _insert(text: str, restore_clipboard: bool):
    # Pasting would destroy a copied picture or file, which can't be put back: type instead.
    if len(text) <= MAX_TYPED and "\n" not in text and _has_non_text():
        keyboard.write(text)
        return
    try:
        previous = pyperclip.paste()
    except Exception:  # noqa: BLE001
        previous = None

    _copy(text)
    time.sleep(0.05)
    keyboard.send("ctrl+v")

    if restore_clipboard and previous:
        def _restore():
            time.sleep(0.6)
            try:
                if pyperclip.paste() == text:
                    pyperclip.copy(previous)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_restore, daemon=True).start()
