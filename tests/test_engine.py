"""Real-model check: Parakeet transcribes generated speech. Skips if the model isn't downloaded."""
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from flow.transcriber import load_transcriber

SENTENCE = "Please send the report to Sarah before Friday."


def speak(path: Path):
    ps = ("Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
          "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
          "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);"
          f"$s.SetOutputToWaveFile('{path}',$f);$s.Speak('{SENTENCE}');$s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


class ParakeetEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.tr = load_transcriber({"engine": "parakeet"})
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"Parakeet not available: {e}")
        cls.audio = speak(Path(tempfile.gettempdir()) / "flow_engine_test.wav")

    def test_transcribes_sentence(self):
        text = self.tr.transcribe(self.audio, prompt="Vocabulary: Sarah.")
        self.assertEqual(text.lower().strip(" ."), SENTENCE.lower().strip(" ."))

    def test_silence_gives_empty_text(self):
        self.assertEqual(self.tr.transcribe(np.zeros(16000, np.float32)), "")


class EngineChoiceTest(unittest.TestCase):
    def test_unknown_engine_rejected(self):
        with self.assertRaises(ValueError):
            load_transcriber({"engine": "nope"})


if __name__ == "__main__":
    unittest.main()
