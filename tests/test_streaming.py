import time
import unittest

import numpy as np

from flow.streaming import LiveTranscriber
from flow.transcriber import build_hint

SR = 16000
BLOCK = int(SR * 0.03)


def tone(seconds):
    t = np.arange(int(SR * seconds)) / SR
    return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def silence(seconds):
    return np.zeros(int(SR * seconds), np.float32)


class FakeTranscribe:
    def __init__(self):
        self.calls = []  # (seconds, prompt)

    def __call__(self, audio, prompt=None):
        self.calls.append((len(audio) / SR, prompt))
        return f"chunk{len(self.calls)}"


def feed(live, audio):
    for i in range(0, len(audio), BLOCK):
        live.feed(audio[i:i + BLOCK])


def wait_for(pred, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not pred():
        time.sleep(0.01)


class LiveTranscriberTest(unittest.TestCase):
    def test_chunk_transcribed_during_pause(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake, hint="Vocabulary: Groq.")
        feed(live, np.concatenate([tone(2.0), silence(0.6)]))
        wait_for(lambda: len(fake.calls) == 1)
        self.assertEqual(len(fake.calls), 1, "first chunk should be transcribed before release")
        feed(live, tone(1.0))
        self.assertEqual(live.finish(), "chunk1 chunk2")
        self.assertEqual(len(fake.calls), 2)

    def test_short_dictation_all_in_tail(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake)
        feed(live, tone(0.8))
        time.sleep(0.1)
        self.assertEqual(fake.calls, [])
        self.assertEqual(live.finish(), "chunk1")

    def test_silent_tail_not_transcribed(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake)
        feed(live, np.concatenate([tone(2.0), silence(0.6)]))
        feed(live, silence(1.0))
        self.assertEqual(live.finish(), "chunk1")
        self.assertEqual(len(fake.calls), 1)

    def test_prompt_has_hint_and_previous_text(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake, hint="Vocabulary: Groq.")
        feed(live, np.concatenate([tone(2.0), silence(0.6), tone(1.0)]))
        live.finish()
        self.assertEqual(fake.calls[0][1], "Vocabulary: Groq.")
        self.assertIn("Vocabulary: Groq.", fake.calls[1][1])
        self.assertIn("chunk1", fake.calls[1][1])

    def test_cancel_returns_nothing(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake)
        feed(live, tone(1.0))
        live.cancel()
        self.assertEqual(live.finish(), "")


    def test_worker_error_is_raised_by_finish(self):
        def boom(audio, prompt=None):
            raise RuntimeError("model crashed")
        live = LiveTranscriber(boom)
        feed(live, tone(1.0))
        with self.assertRaises(RuntimeError):
            live.finish()


class LivePreviewTest(unittest.TestCase):
    def test_partial_text_appears_while_talking(self):
        fake = FakeTranscribe()
        seen = []
        live = LiveTranscriber(fake, on_text=seen.append, preview_s=0.05)
        feed(live, tone(1.0))           # no pause yet: nothing committed
        wait_for(lambda: seen, timeout=2)
        self.assertTrue(seen, "preview text should arrive before release")
        self.assertEqual(live.finish(), fake.calls and f"chunk{len(fake.calls)}")

    def test_preview_includes_committed_text(self):
        fake = FakeTranscribe()
        seen = []
        live = LiveTranscriber(fake, on_text=seen.append, preview_s=0.05)
        feed(live, np.concatenate([tone(2.0), silence(0.6)]))
        wait_for(lambda: any(s.startswith("chunk") for s in seen))
        feed(live, tone(1.0))
        n = len(seen)
        wait_for(lambda: len(seen) > n)
        self.assertRegex(seen[-1], r"^chunk\d+ chunk\d+$")
        live.finish()

    def test_no_preview_on_silence(self):
        fake = FakeTranscribe()
        seen = []
        live = LiveTranscriber(fake, on_text=seen.append, preview_s=0.05)
        feed(live, silence(1.0))
        time.sleep(0.3)
        self.assertEqual(fake.calls, [])
        self.assertEqual(live.finish(), "")

    def test_no_text_after_cancel(self):
        fake = FakeTranscribe()
        seen = []
        live = LiveTranscriber(fake, on_text=seen.append, preview_s=0.05)
        feed(live, tone(1.0))
        live.cancel()
        n = len(seen)
        time.sleep(0.3)
        live.finish()
        self.assertEqual(len(seen), n)


class BuildHintTest(unittest.TestCase):
    def test_adds_learned_and_extra_names(self):
        cfg = {"vocabulary": ["Dilshad"], "learned": {"the chat": "Tejas"}}
        self.assertEqual(build_hint(cfg, ["Darshan", "Tejas"]), "Vocabulary: Dilshad, Tejas, Darshan.")

    def test_capped_at_40_names(self):
        hint = build_hint({}, [f"Name{i}" for i in range(100)])
        self.assertEqual(hint.count(","), 39)

    def test_dedupes_vocab_and_replacements(self):
        cfg = {"vocabulary": ["Dilshad", "OpenAI"],
               "replacements": {"open ai": "OpenAI", "chat gpt": "ChatGPT"}}
        self.assertEqual(build_hint(cfg), "Vocabulary: Dilshad, OpenAI, ChatGPT.")

    def test_empty(self):
        self.assertEqual(build_hint({}), "")

    def test_about_me_comes_first(self):
        cfg = {"about_me": "I'm Dilshad from SRM University.", "vocabulary": ["Deepa"]}
        self.assertEqual(build_hint(cfg), "I'm Dilshad from SRM University. Vocabulary: Deepa.")

    def test_about_me_trimmed(self):
        self.assertLessEqual(len(build_hint({"about_me": "word " * 400})), 600)


if __name__ == "__main__":
    unittest.main()
