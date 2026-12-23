"""Flow — hold a hotkey, speak, release: clean text appears wherever your cursor is.

  * Hold the hotkey (default Ctrl+Win) to dictate, release to insert.
  * Quick-tap the hotkey to go hands-free; tap again to finish.
  * Esc while recording cancels.
"""
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
import winsound
from pathlib import Path

import keyboard
import pyperclip

from flow import startup
from flow.apps import foreground_app, is_chat
from flow.audio import Recorder, SAMPLE_RATE
from flow.cleanup import chat_style, clean, split_enter
from flow.dashboard import PORT, start_dashboard
from flow.inserter import insert_text
from flow.layered import make_dpi_aware
from flow.overlay import Overlay
from flow.screen import EditWatcher, ScreenReader
from flow.single import SingleInstance
from flow.sounds import about_terms, apply_terms
from flow.store import Store
from flow.streaming import LiveTranscriber
from flow.transcriber import build_hint

ROOT = Path(__file__).parent
DASHBOARD_URL = f"http://localhost:{PORT}"
LOG = ROOT / "flow.log"
ENGINE_KEYS = ("engine", "parakeet_model", "model", "device", "compute_type", "language")
WHOLE_WAIT_S = 5.0  # re-hear the whole recording at the end if it takes no longer than this


class App:
    def __init__(self):
        self.store = Store(ROOT)
        self.cfg = self.store.load_config()
        self.ui_q: "queue.Queue" = queue.Queue()
        self.recorder = Recorder(self.cfg["microphone"], self.cfg["mic_ready"])
        self.paused = False
        self.app = ""                    # app being dictated into
        self.last_text = ""
        self.engine_error = ""
        self._engine_lock = threading.Lock()
        self.transcriber = None          # Fast engine (Parakeet), loaded at start
        self.accurate = None             # Accurate engine (Whisper), loaded when first needed
        self._acc_loading = threading.Lock()
        self._acc_busy = threading.Lock()  # one Whisper job at a time (dictation or re-check)
        self.use_accurate = False
        self.live = None
        self.screen = None
        self.dictation_no = 0
        self.hint = build_hint(self.cfg)
        self.busy = False
        self.running = True

        self.root = tk.Tk()
        self.root.withdraw()             # only a message loop: the pill is its own window
        self.overlay = Overlay(self.root, self.recorder.levels)
        self.overlay.show_idle = self.cfg["idle_pill"]
        self.root.after(30, self._drain_ui)

        threading.Thread(target=self.recorder.prepare, daemon=True).start()
        threading.Thread(target=self._load_model, daemon=True).start()
        threading.Thread(target=self._listen_for_hotkey, daemon=True).start()
        self._start_dashboard()
        self._start_tray()

    # ---------- settings ----------
    def reload_config(self, cfg: dict):
        """Called by the dashboard after every change: takes effect on the next dictation."""
        old, self.cfg = self.cfg, cfg
        self.hint = build_hint(cfg)
        self.overlay.show_idle = cfg["idle_pill"]
        self.recorder.configure(cfg["microphone"], cfg["mic_ready"])
        if any(old.get(k) != cfg.get(k) for k in ENGINE_KEYS):
            threading.Thread(target=self._load_model, daemon=True).start()
        if cfg.get("mode") == "accurate" and self.accurate is None:
            threading.Thread(target=self._ensure_accurate, kwargs={"announce": True},
                             daemon=True).start()

    def status(self) -> dict:
        """For the dashboard's status line."""
        return {"mode": self.cfg.get("mode", "fast"),
                "fast_ready": self.transcriber is not None,
                "accurate_ready": self.accurate is not None,
                "accurate_loading": self._acc_loading.locked(),
                "learned": len(self.cfg.get("learned", {})),
                "paused": self.paused,
                "recording": self.recorder.recording,
                "level": round(self.recorder.levels[-1], 3),
                "error": self.engine_error,
                "startup": startup.is_enabled()}

    # ---------- things the dashboard and tray can ask for ----------
    def set_paused(self, on: bool) -> dict:
        self.paused = bool(on)
        self.ui("flash", "Flow is paused" if self.paused else "Flow is back on", 1.8)
        return {"paused": self.paused}

    def set_startup(self, on: bool) -> dict:
        startup.set_enabled(bool(on))
        return {"startup": startup.is_enabled()}

    def set_mode(self, mode: str):
        self.reload_config(self.store.save_config({"mode": mode}))

    def test_mic(self) -> dict:
        if self.busy or self.recorder.recording:
            raise ValueError("Finish your dictation first")
        self.busy = True                 # keeps the hotkey out of the way meanwhile
        try:
            return self.recorder.test()
        finally:
            self.busy = False

    def _start_dashboard(self):
        try:
            self.dashboard = start_dashboard(self.store, self.reload_config,
                                             recheck=self.recheck, status=self.status, actions={
                                                 "pause": lambda b: self.set_paused(b.get("on")),
                                                 "startup": lambda b: self.set_startup(b.get("on")),
                                                 "mics": lambda b: {"mics": self.recorder.refresh_mics()},
                                                 "test_mic": lambda b: self.test_mic()})
            print(f"[flow] dashboard: {DASHBOARD_URL}")
        except OSError as e:
            self.dashboard = None
            print(f"[flow] dashboard not started (port {PORT} busy?): {e}", file=sys.stderr)

    # ---------- model ----------
    def _load_model(self):
        with self._engine_lock:
            self._load_engine()

    def _load_engine(self):
        engine = self.cfg.get("engine", "parakeet")
        name = "Parakeet" if engine == "parakeet" else self.cfg.get("model", "base.en")
        self.transcriber, self.engine_error = None, ""   # free the old engine's memory first
        self.ui("flash", f"Loading {name}…", 600)
        try:
            from flow.transcriber import load_transcriber
            self.transcriber = load_transcriber(self.cfg)
            hk = self.cfg["hotkey"].replace("windows", "win").title()
            self.ui("flash", f"Ready — hold {hk} to talk", 2.5)
            print(f"[flow] ready. Hold {hk} to dictate, tap to go hands-free.")
        except Exception as e:  # noqa: BLE001
            print(f"[flow] model load failed: {e}", file=sys.stderr)
            self.engine_error = f"The speech engine couldn't load: {e}"
            self.ui("flash", "Speech engine couldn't load. Open the dashboard.", 6)
            return
        if self.cfg.get("mode") == "accurate":
            self._ensure_accurate(announce=True)

    def _ensure_accurate(self, announce=False):
        """Load the Accurate engine once; returns it, or None if it failed to load."""
        with self._acc_loading:
            if self.accurate is None:
                name = self.cfg.get("accurate_model", "small.en")
                if announce:
                    self.ui("flash", "Loading Accurate mode…", 600)
                try:
                    from flow.transcriber import Transcriber
                    self.accurate = Transcriber(name, self.cfg.get("device", "auto"),
                                                self.cfg.get("compute_type", "int8"), "en",
                                                self.cfg.get("cpu_threads", 0))
                    print(f"[flow] accurate mode ready ({name})")
                    if announce:
                        self.ui("flash", "Accurate mode ready", 2)
                except Exception as e:  # noqa: BLE001
                    print(f"[flow] accurate model failed to load: {e}", file=sys.stderr)
                    if announce:
                        self.ui("flash", "Accurate mode failed to load (see console)", 4)
            return self.accurate

    def _acc_transcribe(self, audio, prompt=None) -> str:
        with self._acc_busy:
            return self.accurate.transcribe(audio, prompt)

    def recheck(self, rid: str, extra=()) -> str:
        """Re-transcribe a saved recording with the Accurate engine.

        extra: names known when it was dictated (e.g. from the screen then).
        """
        audio = self.store.load_audio(rid)
        if audio is None:
            raise LookupError("This dictation has no saved recording")
        if self._ensure_accurate() is None:
            raise RuntimeError("the Accurate model failed to load")
        raw = self._acc_transcribe(audio, build_hint(self.cfg, extra))
        terms = list(extra) + self._saved_terms()
        text = clean(apply_terms(raw, terms)[0], self.cfg)
        self.store.set_accurate(rid, text)
        print(f"[flow] re-checked {rid}")
        return text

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
                    self.overlay.close()
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(30, self._drain_ui)

    # ---------- hotkey state machine ----------
    def _listen_for_hotkey(self):
        while self.running:      # one bad moment must not leave the hotkey dead
            try:
                self._hotkey_loop()
            except Exception as e:  # noqa: BLE001
                print(f"[flow] hotkey error, starting again: {e}", file=sys.stderr)
                self.ui("state", "idle")
                time.sleep(0.5)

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

            if state == "idle" and down and self.paused:
                self.ui("flash", "Flow is paused", 1.2)
                state = "wait_release"

            elif state == "idle" and down and not self.busy:
                if self.transcriber is None:
                    self.ui("flash", "Still loading model…", 1.5)
                    state = "wait_release"
                else:
                    pressed_at = now
                    state = "holding" if self._begin() else "wait_release"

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

    def _begin(self) -> bool:
        self.live = None
        engine = self.transcriber        # stays the same for this dictation
        self.engine = engine
        self.dictation_no += 1
        # Read names on screen while the user talks (background, never waited on long).
        self.screen = ScreenReader().start() if self.cfg.get("use_screen_words", True) else None
        self.use_accurate = self.cfg.get("mode") == "accurate" and self.accurate is not None
        if self.cfg.get("mode") == "accurate" and not self.use_accurate:
            print("[flow] accurate mode still loading: using fast for this one")
        # In Accurate mode the Fast engine still fills the live words box; the final text
        # comes from one Whisper pass over the whole recording (see _process).
        if self.cfg.get("live_transcription", True):
            on_text = (lambda t: self.ui("live_text", t)) if self.cfg.get("live_preview", True) else None
            if not self.use_accurate or on_text:
                self.live = LiveTranscriber(
                    engine.transcribe, self.hint, on_text=on_text,
                    timed_fn=getattr(engine, "transcribe_timed", None),
                    whole_wait_s=WHOLE_WAIT_S)
        try:
            self.recorder.start(self.live.feed if self.live else None)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] mic error: {e}", file=sys.stderr)
            if self.live:
                self.live.cancel()
                self.live.finish()
                self.live = None
            self.ui("flash", "No microphone found. Check Windows sound settings.", 4)
            return False
        self._cue(880)
        self.ui("state", "listening", False)
        self.app = foreground_app()
        if self.recorder.fell_back:
            print(f"[flow] microphone {self.cfg['microphone']!r} not found: using the default")
        return True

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
            if not len(audio):
                self.ui("flash", "No sound from the microphone", 2.5)
            return
        self.busy = True
        self.ui("state", "processing")
        threading.Thread(target=self._process, args=(audio, live), daemon=True).start()

    def _process(self, audio, live=None):
        keep = self.cfg["save_history"] and self.cfg.get("keep_recordings", 100) > 0
        pasted = False
        try:
            t0 = time.time()
            terms = None
            if self.use_accurate:
                if live:  # live words are done; Whisper re-reads the whole recording
                    live.cancel()
                    threading.Thread(target=live.finish, daemon=True).start()
                terms = self._known_terms()
                raw = self._acc_transcribe(audio, build_hint(self.cfg, terms))
            elif live:
                raw = live.finish()
            else:
                raw = self.engine.transcribe(audio, self.hint)
            if terms is None:
                terms = self._known_terms()
            fixed, swaps = apply_terms(raw, terms)
            if swaps:
                print(f"[flow] fixed {len(swaps)} name(s)")
            text, enter = split_enter(clean(fixed, self.cfg), self.cfg)
            if self.cfg["chat_style"] and is_chat(self.app):
                text = chat_style(text)
            dt = time.time() - t0
            if text or enter:
                self.ui("live_text", text)
                self.last_text = text or self.last_text
                insert_text(text, self.cfg.get("restore_clipboard", True), press_enter=enter)
                pasted = True
            if text:
                if self.cfg.get("learn_from_edits", True):
                    n = self.dictation_no
                    EditWatcher(text, self._learn, lambda: self.dictation_no == n).start()
                print(f"[flow] {len(text.split())} words in {dt:.2f}s")
                if not self.cfg["save_history"]:
                    return
                rec = self.store.append_history(raw, text, len(audio) / SAMPLE_RATE, dt,
                                          audio if keep else None,
                                          mode="accurate" if self.use_accurate else "fast",
                                          fixes=swaps, app=self.app)
                if (keep and not self.use_accurate and self.cfg.get("auto_recheck", True)
                        and len(audio) / SAMPLE_RATE >= self.cfg.get("auto_recheck_s", 15)):
                    threading.Thread(target=self._auto_recheck, args=(rec["id"], terms),
                                     daemon=True).start()
            elif not enter:
                self.ui("flash", "Didn't catch that", 1.5)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] dictation error: {e}", file=sys.stderr)
            if pasted or not keep:
                self.ui("flash", "Something went wrong with that one", 2.5)
            else:   # never lose what was said: History can try the recording again
                self.store.append_history("", "", len(audio) / SAMPLE_RATE, 0, audio,
                                          app=self.app, failed=True)
                self.ui("flash", "That didn't work. Your recording is in History.", 4)
        finally:
            self.busy = False
            self.ui("state", "idle")

    def _saved_terms(self) -> list:
        """Names the user gave or taught: About me + learned + vocabulary."""
        return (about_terms(self.cfg.get("about_me", "")) + list(self.cfg.get("learned", {}).values())
                + list(self.cfg.get("vocabulary", [])))

    def _known_terms(self) -> list:
        """Names Flow can swap misheard words for: screen + About me + learned + vocabulary."""
        screen, self.screen = self.screen, None
        terms = screen.terms(wait_s=0.3) if screen else []
        return terms + self._saved_terms()

    def _auto_recheck(self, rid: str, terms):
        """Long Fast dictation: quietly make an Accurate version for History."""
        saved = set(self._saved_terms())
        try:
            text = self.recheck(rid, [t for t in terms if t not in saved])
        except Exception as e:  # noqa: BLE001
            print(f"[flow] auto re-check failed: {e}", file=sys.stderr)
            return
        if text and not self.busy:
            self.ui("flash", "Better version saved in History", 2.5)

    def _learn(self, wrong: str, right: str):
        try:
            self.reload_config(self.store.add_learned(wrong, right))
        except ValueError:
            return
        print("[flow] learned a word")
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

        item = pystray.MenuItem

        def mode_item(label, mode):
            return item(label, lambda: self.set_mode(mode), radio=True,
                        checked=lambda _: self.cfg.get("mode", "fast") == mode)

        menu = pystray.Menu(
            item("Open Flow", lambda: webbrowser.open(DASHBOARD_URL), default=True),
            item("Copy last dictation", lambda: pyperclip.copy(self.last_text),
                 enabled=lambda _: bool(self.last_text)),
            pystray.Menu.SEPARATOR,
            mode_item("Fast", "fast"), mode_item("Accurate", "accurate"),
            pystray.Menu.SEPARATOR,
            item("Pause", lambda: self.set_paused(not self.paused), checked=lambda _: self.paused),
            item("Start with Windows", lambda: self.set_startup(not startup.is_enabled()),
                 checked=lambda _: startup.is_enabled()),
            pystray.Menu.SEPARATOR,
            item("Quit", lambda icon, _: self.quit(icon)),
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


def log_to_file():
    """Started without a console (pythonw): keep messages in flow.log, newest run only.
    Messages never contain what you said."""
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(LOG, "w", encoding="utf-8", buffering=1)


def main():
    log_to_file()
    lock = SingleInstance()
    if not lock.first:
        print("[flow] already running: opening the dashboard")
        webbrowser.open(DASHBOARD_URL)
        return
    make_dpi_aware()
    app = App()
    if not app.cfg["setup_done"]:
        webbrowser.open(DASHBOARD_URL)
    app.run()


if __name__ == "__main__":
    main()
