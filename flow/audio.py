"""Microphone capture with live level metering."""
import threading
from collections import deque

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000


class Recorder:
    def __init__(self):
        self._chunks = []
        self._lock = threading.Lock()
        self._stream = None
        self._on_block = None
        # Recent RMS levels (0..1) for the waveform overlay.
        self.levels = deque([0.0] * 32, maxlen=32)

    def _callback(self, indata, frames, time_info, status):
        mono = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(mono)
        if self._on_block is not None:
            self._on_block(mono)
        rms = float(np.sqrt(np.mean(mono ** 2)))
        # Perceptual-ish scaling so normal speech fills the bars.
        self.levels.append(min(1.0, (rms * 18) ** 0.7))

    def start(self, on_block=None):
        """Start capturing. on_block(mono_block) is called for every audio block."""
        with self._lock:
            self._chunks = []
        self._on_block = on_block
        self.levels.extend([0.0] * 32)
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            blocksize=int(SAMPLE_RATE * 0.03), callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> np.ndarray:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self._on_block = None
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
            self._chunks = []
        self.levels.extend([0.0] * 32)
        return audio
