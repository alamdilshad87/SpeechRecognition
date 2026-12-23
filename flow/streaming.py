"""Transcribe while the user is still talking.

Audio is split at natural pauses. Each finished phrase is transcribed in a
background thread, so when the hotkey is released only the last phrase is left.
While the worker is idle it also previews the phrase in progress, so words
appear on screen as they are spoken (on_text callback).

A phrase heard on its own is often misheard, so with an engine that reports when
each word was said (timed_fn), every phrase is transcribed together with the audio
before it, and only the new words are kept.
"""
import queue
import threading
import time

import numpy as np

SAMPLE_RATE = 16000
SPEECH_RMS = 0.01        # block louder than this counts as speech
MIN_TAIL_SPEECH_S = 0.1  # ignore a tail with less speech than this
MIN_PREVIEW_GROWTH_S = 0.3  # new speech needed before another preview
FORCE_SPLIT_S = 12.0     # past this, split at a short pause (SHORT_PAUSE_S)
SHORT_PAUSE_S = 0.2      # shorter gaps than this are often inside a word
LAST_RESORT_S = 20.0     # past this, split at the first quiet block
CONTEXT_CHARS = 200      # previous text passed to Whisper for continuity
CONTEXT_S = 10.0         # earlier audio heard again with each new phrase (timed_fn)
START_SPEED = 0.2        # seconds of work per second of audio, until measured
MAX_PREVIEW_WORK_S = 1.5  # skip live previews that would take longer than this
MAX_PHRASE_WORK_S = 2.5  # earlier audio is added only while a phrase stays this quick


def new_words(tokens, since_s: float) -> str:
    """Text of the (token, seconds) pairs said at or after since_s.

    Tokens before the first new word start (a leading space) finish an older word or
    sentence, so they are dropped.
    """
    if since_s <= 0:
        return " ".join("".join(t for t, _ in tokens).split())
    kept = [t for t, at in tokens if at >= since_s]
    while kept and not kept[0].startswith(" "):
        kept.pop(0)
    return " ".join("".join(kept).split())


class LiveTranscriber:
    def __init__(self, transcribe_fn, hint: str = "", pause_s: float = 0.45,
                 min_chunk_s: float = 1.5, on_text=None, preview_s: float = 0.5,
                 timed_fn=None, context_s: float = CONTEXT_S, whole_wait_s: float = 0.0):
        """whole_wait_s: hear the whole recording once more at the end when this computer
        can do that within so many seconds (most accurate). 0 = never."""
        self._transcribe = transcribe_fn
        self._timed = timed_fn
        self._context_n = int(context_s * SAMPLE_RATE)
        self._before = np.zeros(0, dtype=np.float32)  # audio already turned into text
        self._gap_s = 0.0
        self._whole_wait_s = whole_wait_s
        self._pieces: list = []     # every committed piece, for the whole-recording pass
        self._speed = None          # measured seconds of work per second of audio
        self._preview_took_s = 0.0
        self._skip = False          # the whole-recording pass replaces the queued pieces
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
                    self._quiet_s >= self._pause_s
                    or (self._pending_s >= FORCE_SPLIT_S and self._quiet_s >= SHORT_PAUSE_S)
                    or self._pending_s >= LAST_RESORT_S):
                self._commit_locked()

    def _commit_locked(self):
        piece = np.concatenate(self._pending)
        if self._whole_wait_s:
            self._pieces.append(piece)
        self._jobs.put((piece, min(self._quiet_s, self._pause_s)))
        self._pending, self._pending_s, self._speech_s, self._quiet_s = [], 0.0, 0.0, 0.0
        self._previewed_speech_s = 0.0

    # ---- worker ----
    def _measured(self, fn, audio, *args):
        """Run the engine and keep track of how fast it is right now."""
        t0 = time.perf_counter()
        out = fn(audio, *args)
        now = (time.perf_counter() - t0) / max(0.5, len(audio) / SAMPLE_RATE)
        self._speed = now if self._speed is None else (self._speed + now) / 2
        return out

    def _work_for(self, n_samples: int) -> float:
        speed = START_SPEED if self._speed is None else self._speed
        return n_samples / SAMPLE_RATE * speed

    def _hear(self, audio) -> str:
        """Text of a piece, heard together with the audio before it when there is time."""
        if not self._timed:
            return self._measured(self._transcribe, audio, self._prompt()).strip()
        # On a busy computer the extra listening would pile up: use less of it, or none.
        per_sample = self._work_for(SAMPLE_RATE) / SAMPLE_RATE
        room = int(MAX_PHRASE_WORK_S / max(per_sample, 1e-9)) - len(audio)
        n = min(len(self._before), max(0, room)) if self._jobs.empty() or self._finishing else 0
        before = self._before[len(self._before) - n:]
        since = max(0.0, n / SAMPLE_RATE - self._gap_s / 2)
        return new_words(self._measured(self._timed, np.concatenate([before, audio])), since)

    def _remember(self, audio, gap_s):
        """gap_s: silence at the end of this piece. Engines can stamp a word a little
        early, so a word stamped in the second half of that gap counts as new."""
        self._gap_s = gap_s
        if self._timed and self._context_n:
            self._before = np.concatenate([self._before, audio])[-self._context_n:]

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
                    or self._speech_s - self._previewed_speech_s
                    < max(MIN_PREVIEW_GROWTH_S, self._preview_took_s)
                    or self._work_for(int(self._pending_s * SAMPLE_RATE)) > MAX_PREVIEW_WORK_S):
                return
            audio = np.concatenate(self._pending)
            self._previewed_speech_s = self._speech_s
        t0 = time.perf_counter()
        partial = self._measured(self._transcribe, audio, self._prompt()).strip()
        self._preview_took_s = time.perf_counter() - t0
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
            audio, gap_s = audio
            if self._cancelled or self._error or self._skip:
                continue
            try:
                text = self._hear(audio)
                self._remember(audio, gap_s)
            except Exception as e:  # noqa: BLE001 - re-raised in finish()
                self._error = e
                continue
            if text and not self._cancelled:
                self._texts.append(text)
                self._emit()

    # ---- called when the hotkey is released / cancelled ----
    def _can_hear_whole(self) -> bool:
        return (len(self._pieces) > 1 and self._speed is not None
                and self._work_for(sum(len(p) for p in self._pieces)) <= self._whole_wait_s)

    def finish(self) -> str:
        with self._lock:
            self._finishing = True
            if not self._cancelled and self._speech_s >= MIN_TAIL_SPEECH_S:
                self._commit_locked()
            whole = self._skip = not self._cancelled and self._can_hear_whole()
        self._jobs.put(None)
        self._worker.join()
        if self._error and not self._cancelled:
            raise self._error
        if self._cancelled:
            return ""
        if whole:
            text = self._transcribe(np.concatenate(self._pieces), self._hint or None).strip()
            if text:
                return text
        return " ".join(self._texts)

    def cancel(self):
        self._cancelled = True
