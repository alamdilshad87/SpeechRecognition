"""Insert text into whatever app has focus, via clipboard paste."""
import threading
import time

import keyboard
import pyperclip


def insert_text(text: str, restore_clipboard: bool = True):
    if not text:
        return
    try:
        previous = pyperclip.paste()
    except Exception:
        previous = None

    pyperclip.copy(text)
    time.sleep(0.05)
    keyboard.send("ctrl+v")

    if restore_clipboard and previous is not None:
        def _restore():
            time.sleep(0.6)
            try:
                if pyperclip.paste() == text:
                    pyperclip.copy(previous)
            except Exception:
                pass
        threading.Thread(target=_restore, daemon=True).start()
