"""Microphone capture with live level metering.

Opening a microphone takes 0.3 s or more, which would cut off the first words, so the
stream is opened ahead of time and kept stopped. No audio is captured until start().
"""
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK = int(SAMPLE_RATE * 0.03)


def level_of(block: np.ndarray) -> float:
    """0..1, scaled so normal speech fills most of the range."""
    return min(1.0, (float(np.sqrt(np.mean(block ** 2))) * 18) ** 0.7) if len(block) else 0.0


def list_mics(refresh: bool = False) -> list:
    """Names of the microphones Windows offers. refresh=True notices newly plugged ones
    (only safe while no stream is open)."""
    if refresh:
        sd._terminate()
        sd._initialize()
    names = []
    for d in sd.query_devices():
        if (d["max_input_channels"] > 0 and "DirectSound" in sd.query_hostapis(d["hostapi"])["name"]
                and not d["name"].startswith("Primary Sound")):
            names.append(d["name"])
    return list(dict.fromkeys(names))


def find_mic(name: str):
    """Device index for a microphone name; None means the Windows default."""
    if name:
        for i, d in enumerate(sd.query_devices()):
            if (d["name"] == name and d["max_input_channels"] > 0
                    and "DirectSound" in sd.query_hostapis(d["hostapi"])["name"]):
                return i
    return None


def judge(audio: np.ndarray) -> dict:
    """Verdict for the microphone test."""
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    verdict = ("silent" if peak < 0.01 else "quiet" if peak < 0.06
               else "loud" if peak > 0.985 else "good")
    return {"peak": round(peak, 3), "verdict": verdict}


class Recorder:
    def __init__(self, mic: str = "", keep_ready: bool = True):
        self._chunks = []
        self._lock = threading.Lock()
        self._gate = threading.RLock()  # one open/start/stop at a time
        self._stream = None
        self._on_block = None
        self.mic, self.keep_ready = mic, keep_ready
        self.fell_back = False          # the chosen mic was missing: using the default
        self.recording = False
        # Recent levels (0..1) for the waveform overlay.
        self.levels = deque([0.0] * 32, maxlen=32)

    def _callback(self, indata, frames, time_info, status):
        if not self.recording:
            return
        mono = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(mono)
        if self._on_block is not None:
            self._on_block(mono)
        self.levels.append(level_of(mono))

    def _open(self):
        device = find_mic(self.mic)
        self.fell_back = bool(self.mic) and device is None
        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                      blocksize=BLOCK, device=device, callback=self._callback)

    def _close(self):
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.close()
            except Exception:  # noqa: BLE001 - an unplugged device can fail to close
                pass

    def prepare(self):
        """Open the microphone ahead of time (stopped), so start() is instant."""
        with self._gate:
            if self._stream is None and self.keep_ready and not self.recording:
                try:
                    self._open()
                except Exception:  # noqa: BLE001 - start() will try again and report it
                    self._stream = None

    def configure(self, mic: str, keep_ready: bool):
        """Apply microphone settings (after the current dictation, if one is running)."""
        with self._gate:
            if (mic, keep_ready) == (self.mic, self.keep_ready):
                return
            self.mic, self.keep_ready = mic, keep_ready
            if not self.recording:
                self._close()
                self.prepare()

    def refresh_mics(self) -> list:
        with self._gate:
            if self.recording:
                return list_mics()
            self._close()
            names = list_mics(refresh=True)
            self.prepare()
            return names

    def start(self, on_block=None):
        """Start capturing. on_block(mono_block) is called for every audio block."""
        with self._gate:
            with self._lock:
                self._chunks = []
            self._on_block = on_block
            self.levels.extend([0.0] * 32)
            self.recording = True
            try:
                try:
                    if self._stream is None:
                        self._open()
                    self._stream.start()
                except Exception:  # noqa: BLE001 - e.g. unplugged since it was opened
                    self._close()
                    list_mics(refresh=True)
                    self._open()
                    self._stream.start()
            except Exception:
                self.recording = False
                self._on_block = None
                self._close()
                raise

    def stop(self) -> np.ndarray:
        with self._gate:
            if self._stream is not None:
                try:
                    self._stream.stop()
                except Exception:  # noqa: BLE001
                    self._close()
            self.recording = False
            self._on_block = None
            with self._lock:
                audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
                self._chunks = []
            self.levels.extend([0.0] * 32)
            # No sound at all means the device went away: open a fresh one next time.
            if not self.keep_ready or not len(audio):
                self._close()
        if self._stream is None:
            threading.Thread(target=self.prepare, daemon=True).start()
        return audio

    def test(self, seconds: float = 3.0) -> dict:
        """Listen for a moment and say how the microphone sounds. Nothing is kept."""
        if self.recording:
            raise ValueError("Finish your dictation first")
        self.start()
        time.sleep(seconds)
        return {**judge(self.stop()), "fell_back": self.fell_back}
