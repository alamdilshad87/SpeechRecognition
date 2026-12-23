"""Local speech-to-text using faster-whisper."""
import numpy as np


MAX_HINT_WORDS = 40
MAX_ABOUT_CHARS = 400  # Whisper only reads the last ~224 tokens of a prompt


def build_hint(cfg: dict, extra=()) -> str:
    """Names and jargon Whisper should expect, as an initial prompt.

    extra: more names, e.g. words read from the screen.
    """
    words = (list(cfg.get("vocabulary", [])) + list(cfg.get("replacements", {}).values())
             + list(cfg.get("learned", {}).values()) + list(extra))
    unique = list(dict.fromkeys(w.strip() for w in words if w and w.strip()))[:MAX_HINT_WORDS]
    about = " ".join((cfg.get("about_me") or "").split())[:MAX_ABOUT_CHARS]
    vocab = f"Vocabulary: {', '.join(unique)}." if unique else ""
    return " ".join(p for p in (about, vocab) if p)


class Transcriber:
    def __init__(self, model="small.en", device="auto", compute_type="int8", language="en",
                 cpu_threads=0):
        from faster_whisper import WhisperModel
        self.language = language
        self.model = WhisperModel(model, device=device, compute_type=compute_type,
                                  cpu_threads=cpu_threads)
        # Warm-up so the first real dictation is fast.
        self.transcribe(np.zeros(16000, dtype=np.float32))

    def transcribe(self, audio: np.ndarray, prompt: str | None = None) -> str:
        segments, _ = self.model.transcribe(
            audio,
            language=self.language or None,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip()


class ParakeetTranscriber:
    """NVIDIA Parakeet TDT 0.6B via ONNX Runtime on the CPU.

    v3 (default) heard the user's accent best in tools/voicetest.py; v2 is English-only.

    Much faster than Whisper here: its cost grows with clip length instead of a
    fixed 30-second window. It takes no prompt, so vocabulary hints are ignored.
    """
    MODEL = "nemo-parakeet-tdt-0.6b-v3"
    SILENCE_RMS = 0.003

    def __init__(self, quantization="int8", model=None):
        import onnx_asr
        self.model = onnx_asr.load_model(model or self.MODEL, quantization=quantization)
        self._timed = self.model.with_timestamps()
        self.transcribe(np.full(16000, 0.01, dtype=np.float32))  # warm-up

    def transcribe(self, audio: np.ndarray, prompt: str | None = None) -> str:
        if len(audio) == 0 or float(np.sqrt(np.mean(audio ** 2))) < self.SILENCE_RMS:
            return ""
        return self.model.recognize(audio.astype(np.float32), sample_rate=16000).strip()

    def transcribe_timed(self, audio: np.ndarray) -> list:
        """[(token, seconds from the start), ...]; a token starting with a space starts a word."""
        if len(audio) == 0 or float(np.sqrt(np.mean(audio ** 2))) < self.SILENCE_RMS:
            return []
        r = self._timed.recognize(audio.astype(np.float32), sample_rate=16000)
        return list(zip(r.tokens or [], r.timestamps or []))


def load_transcriber(cfg: dict):
    engine = cfg.get("engine", "parakeet")
    if engine == "parakeet":
        return ParakeetTranscriber(cfg.get("parakeet_quantization", "int8"),
                                   cfg.get("parakeet_model"))
    if engine == "whisper":
        return Transcriber(cfg.get("model", "base.en"), cfg.get("device", "auto"),
                           cfg.get("compute_type", "int8"), cfg.get("language", "en"),
                           cfg.get("cpu_threads", 0))
    raise ValueError(f"Unknown engine {engine!r}: use 'parakeet' or 'whisper'")
