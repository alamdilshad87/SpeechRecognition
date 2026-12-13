"""Flow — hold a hotkey, speak, release: clean text appears wherever your cursor is.

  * Hold the hotkey (default Ctrl+Win) to dictate, release to insert.
  * Quick-tap the hotkey to go hands-free; tap again to finish.
  * Esc while recording cancels.
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
import winsound
from pathlib import Path

import keyboard

from flow.audio import Recorder, SAMPLE_RATE
from flow.cleanup import clean
from flow.dashboard import PORT, start_dashboard
from flow.inserter import insert_text
from flow.overlay import Overlay
from flow.screen import EditWatcher, ScreenReader
from flow.sounds import apply_terms
from flow.store import Store
from flow.streaming import LiveTranscriber
from flow.transcriber import build_hint

ROOT = Path(__file__).parent
DASHBOARD_URL = f"http://localhost:{PORT}"


class App:
    def __init__(self):
        self.store = Store(ROOT)
        self.cfg = self.store.load_config()
        self.ui_q: "queue.Queue" = queue.Queue()
        self.recorder = Recorder()
        self.transcriber = None
        self.live = None
        self.screen = None
        self.dictation_no = 0
        self.hint = build_hint(self.cfg)
        self.busy = False
        self.running = True

        self.root = tk.Tk()
        self.root.title("Flow")
        self.overlay = Overlay(self.root, self.recorder.levels)
        self.root.after(30, self._drain_ui)

        threading.Thread(target=self._load_model, daemon=True).start()
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        self._start_dashboard()
        self._start_tray()

    # ---------- settings ----------
    def reload_config(self, cfg: dict):
        """Called by the dashboard after every change: takes effect on the next dictation."""
        self.cfg = cfg
        self.hint = build_hint(cfg)

    def _start_dashboard(self):
        try:
            self.dashboard = start_dashboard(self.store, self.reload_config)
            print(f"[flow] dashboard: {DASHBOARD_URL}")
        except OSError as e:
            self.dashboard = None
            print(f"[flow] dashboard not started (port {PORT} busy?): {e}", file=sys.stderr)

    # ---------- model ----------
    def _load_model(self):
        engine = self.cfg.get("engine", "parakeet")
        name = "Parakeet" if engine == "parakeet" else self.cfg.get("model", "base.en")
        self.ui("flash", f"Loading {name}…", 600)
        from flow.transcriber import load_transcriber
        try:
            self.transcriber = load_transcriber(self.cfg)
            hk = self.cfg["hotkey"].replace("windows", "win").title()
            self.ui("flash", f"Ready — hold {hk} to talk", 2.5)
            print(f"[flow] ready. Hold {hk} to dictate, tap to go hands-free.")
        except Exception as e:  # noqa: BLE001
            print(f"[flow] model load failed: {e}", file=sys.stderr)
            self.ui("flash", "Model failed to load (see console)", 6)

    # ---------- UI thread plumbing ----------
    def ui(self, *msg):
        self.ui_q.put(msg)

    def _drain_ui(self):
        try:
            while True:
                kind, *args = self.ui_q.get_nowait()
                if kind == "state":
                    self.overlay.set_state(*args)
                elif kind == "flash":
                    self.overlay.flash(*args)
                elif kind == "live_text":
                    self.overlay.set_live_text(*args)
                elif kind == "quit":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(30, self._drain_ui)

    # ---------- hotkey state machine ----------
    def _hotkey_loop(self):
        state = "idle"          # idle | holding | locked | wait_release
        pressed_at = 0.0
        bad_hotkey = None
        while self.running:
            hotkey = self.cfg["hotkey"]          # read live: the dashboard can change it
            tap_s = self.cfg.get("tap_to_lock_ms", 300) / 1000
            try:
                down = keyboard.is_pressed(hotkey)
            except ValueError:
                if bad_hotkey != hotkey:
                    bad_hotkey = hotkey
                    self.ui("flash", f"Unknown hotkey '{hotkey}' (fix in dashboard)", 5)
                time.sleep(0.2)
                continue
            now = time.time()

            if state == "idle" and down and not self.busy:
                if self.transcriber is None:
                    self.ui("flash", "Still loading model…", 1.5)
                    state = "wait_release"
                else:
                    self._begin()
                    pressed_at, state = now, "holding"

            elif state == "holding" and not down:
                if now - pressed_at < tap_s:
                    state = "locked"
                    self.ui("state", "listening", True)
                else:
                    self._finish()
                    state = "idle"

            elif state == "locked" and down:
                self._finish()
                state = "wait_release"

            elif state == "wait_release" and not down:
                state = "idle"

            if state in ("holding", "locked") and keyboard.is_pressed("esc"):
                self._cancel()
                state = "wait_release"

            time.sleep(0.015)

    def _cue(self, freq):
        if self.cfg.get("sound_cues", True):
            threading.Thread(target=winsound.Beep, args=(freq, 45), daemon=True).start()

    def _begin(self):
        self.live = None
        self.dictation_no += 1
        # Read names on screen while the user talks (background, never waited on long).
        self.screen = ScreenReader().start() if self.cfg.get("use_screen_words", True) else None
        if self.cfg.get("live_transcription", True):
            on_text = (lambda t: self.ui("live_text", t)) if self.cfg.get("live_preview", True) else None
            self.live = LiveTranscriber(self.transcriber.transcribe, self.hint, on_text=on_text)
        try:
            self.recorder.start(self.live.feed if self.live else None)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] mic error: {e}", file=sys.stderr)
            if self.live:
                self.live.cancel()
                self.live.finish()
                self.live = None
            self.ui("flash", "Microphone unavailable", 3)
            return
        self._cue(880)
        self.ui("state", "listening", False)

    def _cancel(self):
        self.recorder.stop()
        if self.live:
            self.live.cancel()
            threading.Thread(target=self.live.finish, daemon=True).start()
            self.live = None
        self._cue(330)
        self.ui("state", "idle")
        self.ui("flash", "Cancelled", 1.2)

    def _finish(self):
        audio = self.recorder.stop()
        live, self.live = self.live, None
        self._cue(660)
        if len(audio) < SAMPLE_RATE * self.cfg.get("min_duration_s", 0.3):
            if live:
                live.cancel()
                threading.Thread(target=live.finish, daemon=True).start()
            self.ui("state", "idle")
            return
        self.busy = True
        self.ui("state", "processing")
        threading.Thread(target=self._process, args=(audio, live), daemon=True).start()

    def _process(self, audio, live=None):
        try:
            t0 = time.time()
            if live:
                raw = live.finish()
            else:
                raw = self.transcriber.transcribe(audio, self.hint)
            fixed, swaps = apply_terms(raw, self._known_terms())
            if swaps:
                print(f"[flow] name fixes: {swaps}")
            text = clean(fixed, self.cfg)
            dt = time.time() - t0
            if text:
                self.ui("live_text", text)
                insert_text(text, self.cfg.get("restore_clipboard", True))
                if self.cfg.get("learn_from_edits", True):
                    n = self.dictation_no
                    EditWatcher(text, self._learn, lambda: self.dictation_no == n).start()
                keep = self.cfg.get("keep_recordings", 100) > 0
                self.store.append_history(raw, text, len(audio) / SAMPLE_RATE, dt,
                                          audio if keep else None)
                print(f"[flow] ({dt:.2f}s) {text!r}")
            else:
                self.ui("flash", "Didn't catch that", 1.5)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] transcription error: {e}", file=sys.stderr)
            self.ui("flash", "Transcription failed", 2)
        finally:
            self.busy = False
            self.ui("state", "idle")

    def _known_terms(self) -> list:
        """Names Flow can swap misheard words for: screen + learned + vocabulary."""
        screen, self.screen = self.screen, None
        terms = screen.terms(wait_s=0.3) if screen else []
        return terms + list(self.cfg.get("learned", {}).values()) + list(self.cfg.get("vocabulary", []))

    def _learn(self, wrong: str, right: str):
        try:
            self.reload_config(self.store.add_learned(wrong, right))
        except ValueError:
            return
        print(f"[flow] learned: {wrong!r} -> {right!r}")
        self.ui("flash", f"Learned: {wrong} → {right}", 2.5)

    # ---------- tray ----------
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((4, 18, 60, 46), radius=14, fill=(17, 17, 20, 255))
        for i, h in enumerate((6, 14, 20, 14, 6)):
            x = 18 + i * 7
            d.line((x, 32 - h / 2, x, 32 + h / 2), fill=(245, 245, 247, 255), width=3)

        def open_file(path):
            return lambda: os.startfile(path) if Path(path).exists() else None

        menu = pystray.Menu(
            pystray.MenuItem("Open dashboard", lambda: webbrowser.open(DASHBOARD_URL), default=True),
            pystray.MenuItem("Edit config file", open_file(self.store.config_path)),
            pystray.MenuItem("Quit", lambda icon, _: self.quit(icon)),
        )
        self.tray = pystray.Icon("flow", img, "Flow dictation", menu)
        self.tray.run_detached()

    def quit(self, icon=None):
        self.running = False
        if icon:
            icon.stop()
        self.ui("quit")

    def run(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            if getattr(self, "tray", None):
                self.tray.stop()


if __name__ == "__main__":
    App().run()
