"""Transcribe while the user is still talking.

Audio is split at natural pauses. Each finished phrase is transcribed in a
background thread, so when the hotkey is released only the last phrase is left.
While the worker is idle it also previews the phrase in progress, so words
appear on screen as they are spoken (on_text callback).
"""
import queue
import threading

import numpy as np

SAMPLE_RATE = 16000
SPEECH_RMS = 0.01        # block louder than this counts as speech
MIN_TAIL_SPEECH_S = 0.1  # ignore a tail with less speech than this
MIN_PREVIEW_GROWTH_S = 0.3  # new speech needed before another preview
FORCE_SPLIT_S = 12.0     # past this, split at the first quiet block
CONTEXT_CHARS = 200      # previous text passed to Whisper for continuity


class LiveTranscriber:
    def __init__(self, transcribe_fn, hint: str = "", pause_s: float = 0.45,
                 min_chunk_s: float = 1.5, on_text=None, preview_s: float = 0.5):
        self._transcribe = transcribe_fn
        self._hint = hint
        self._pause_s = pause_s
        self._min_chunk_s = min_chunk_s
        self._on_text = on_text
        self._preview_s = preview_s

        self._lock = threading.Lock()
        self._pending: list = []
        self._pending_s = 0.0
        self._speech_s = 0.0
        self._quiet_s = 0.0
        self._previewed_speech_s = 0.0

        self._texts: list = []
        self._cancelled = False
        self._finishing = False
        self._error = None
        self._jobs: "queue.Queue" = queue.Queue()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    # ---- called from the audio thread ----
    def feed(self, block: np.ndarray):
        if self._cancelled:
            return
        dur = len(block) / SAMPLE_RATE
        loud = float(np.sqrt(np.mean(block ** 2))) > SPEECH_RMS if len(block) else False
        with self._lock:
            self._pending.append(block)
            self._pending_s += dur
            if loud:
                self._speech_s += dur
                self._quiet_s = 0.0
                return
            self._quiet_s += dur
            if self._speech_s >= self._min_chunk_s and (
                    self._quiet_s >= self._pause_s or self._pending_s >= FORCE_SPLIT_S):
                self._commit_locked()

    def _commit_locked(self):
        self._jobs.put(np.concatenate(self._pending))
        self._pending, self._pending_s, self._speech_s, self._quiet_s = [], 0.0, 0.0, 0.0
        self._previewed_speech_s = 0.0

    # ---- worker ----
    def _prompt(self):
        context = " ".join(self._texts)[-CONTEXT_CHARS:]
        prompt = " ".join(p for p in (self._hint, context) if p)
        return prompt or None

    def _emit(self, partial: str = ""):
        if self._on_text and not self._cancelled:
            self._on_text(" ".join(t for t in self._texts + [partial] if t))

    def _preview(self):
        with self._lock:
            if (self._finishing or self._cancelled
                    or self._speech_s - self._previewed_speech_s < MIN_PREVIEW_GROWTH_S):
                return
            audio = np.concatenate(self._pending)
            self._previewed_speech_s = self._speech_s
        partial = self._transcribe(audio, self._prompt()).strip()
        if self._jobs.empty():  # a commit may have landed meanwhile; then skip stale text
            self._emit(partial)

    def _run(self):
        while True:
            try:
                audio = self._jobs.get(timeout=self._preview_s) if self._on_text else self._jobs.get()
            except queue.Empty:
                if not self._error:
                    try:
                        self._preview()
                    except Exception as e:  # noqa: BLE001 - re-raised in finish()
                        self._error = e
                continue
            if audio is None:
                return
            if self._cancelled or self._error:
                continue
            try:
                text = self._transcribe(audio, self._prompt()).strip()
            except Exception as e:  # noqa: BLE001 - re-raised in finish()
                self._error = e
                continue
            if text and not self._cancelled:
                self._texts.append(text)
                self._emit()

    # ---- called when the hotkey is released / cancelled ----
    def finish(self) -> str:
        with self._lock:
            self._finishing = True
            if not self._cancelled and self._speech_s >= MIN_TAIL_SPEECH_S:
                self._commit_locked()
        self._jobs.put(None)
        self._worker.join()
        if self._error and not self._cancelled:
            raise self._error
        return "" if self._cancelled else " ".join(self._texts)

    def cancel(self):
        self._cancelled = True
