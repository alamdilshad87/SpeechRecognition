"""Read text from the app you are typing into (Windows UI Automation).

Two jobs, both in background threads so dictation never waits on them:
- ScreenReader: when you start talking, collect name-like words on screen.
- EditWatcher: after Flow pastes, watch the text box and learn your fixes.

Text read here stays in memory only; it is never written to disk.
Password boxes are never read.
"""
import sys
import threading
import time

from flow.learn import edit_fixes
from flow.sounds import screen_terms


def _auto():
    import uiautomation as auto  # imported lazily: slow, and Windows-only
    return auto


def _is_password(ctrl) -> bool:
    try:
        return bool(ctrl.IsPassword)
    except Exception:  # noqa: BLE001
        return True  # can't tell: treat as private


def _read_box(ctrl):
    """Text of a text box, or None if it can't be read."""
    if ctrl is None or _is_password(ctrl):
        return None
    try:
        pattern = ctrl.GetValuePattern()
        if pattern is not None:
            value = pattern.Value
            if value:
                return value
    except Exception:  # noqa: BLE001
        pass
    try:
        pattern = ctrl.GetTextPattern()
        if pattern is not None:
            return pattern.DocumentRange.GetText(20000)
    except Exception:  # noqa: BLE001
        pass
    return None


def _runtime_id(ctrl):
    try:
        return tuple(ctrl.GetRuntimeId())
    except Exception:  # noqa: BLE001
        return None


def read_window_text(max_s: float = 2.0, max_chars: int = 50000) -> str:
    """Visible text of the window in front: its focused box plus element names."""
    auto = _auto()
    with auto.UIAutomationInitializerInThread():
        focused = auto.GetFocusedControl()
        if focused is None:
            return ""
        parts, chars = [], 0
        box = _read_box(focused)
        if box:
            parts.append(box[-max_chars:])
            chars += len(parts[0])
        win = focused.GetTopLevelControl() or focused
        t0 = time.perf_counter()
        for ctrl, _depth in auto.WalkControl(win, maxDepth=40):
            if chars >= max_chars or time.perf_counter() - t0 > max_s:
                break
            try:
                name = ctrl.Name
            except Exception:  # noqa: BLE001
                continue
            if name and not _is_password(ctrl):
                parts.append(name)
                chars += len(name)
        return "\n".join(parts)


class ScreenReader:
    """Collects screen words in the background; ask for them when needed."""

    def __init__(self):
        self._terms = []
        self._done = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            self._terms = screen_terms(read_window_text())
        except Exception as e:  # noqa: BLE001
            print(f"[flow] screen words unavailable: {e}", file=sys.stderr)
        finally:
            self._done.set()

    def terms(self, wait_s: float = 0.3) -> list:
        self._done.wait(wait_s)
        return list(self._terms)


class EditWatcher:
    """After a paste, watch the text box and report words the user corrected."""

    def __init__(self, pasted: str, on_fix, is_current, settle_s=0.5, every_s=1.5, max_s=45):
        self.pasted, self.on_fix, self.is_current = pasted, on_fix, is_current
        self.settle_s, self.every_s, self.max_s = settle_s, every_s, max_s

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            auto = _auto()
            with auto.UIAutomationInitializerInThread():
                fixes = self._watch(auto)
            for wrong, right in fixes:
                self.on_fix(wrong, right)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] edit watch stopped: {e}", file=sys.stderr)

    def _watch(self, auto):
        time.sleep(self.settle_s)
        box = auto.GetFocusedControl()
        rid = _runtime_id(box)
        before = _read_box(box)
        if not before or rid is None or self.pasted.strip() not in before:
            return []  # can't see our text in this box: nothing to learn
        last, t0 = before, time.monotonic()
        while time.monotonic() - t0 < self.max_s:
            time.sleep(self.every_s)
            if not self.is_current():
                break  # a new dictation started
            now = auto.GetFocusedControl()
            if now is None or _runtime_id(now) != rid:
                break  # moved to another box or app
            text = _read_box(box)
            if not text:
                break  # box cleared, e.g. message sent: keep the last read
            last = text
        return edit_fixes(self.pasted, before, last)
