import time
import unittest
from unittest import mock

import numpy as np

from flow.streaming import LiveTranscriber, new_words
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


class FakeTimed:
    """A timestamping engine: says one word per second of audio it is given."""
    def __init__(self):
        self.calls = []

    def __call__(self, audio):
        secs = len(audio) / SR
        self.calls.append(secs)
        return [(f" w{i}", i + 0.5) for i in range(int(secs))]


class EarlierAudioTest(unittest.TestCase):
    def test_piece_is_heard_with_audio_before_it(self):
        timed = FakeTimed()
        live = LiveTranscriber(FakeTranscribe(), timed_fn=timed, context_s=5)
        feed(live, np.concatenate([tone(3.0), silence(0.6)]))
        wait_for(lambda: len(timed.calls) == 1)
        feed(live, tone(2.0))
        live.finish()
        self.assertAlmostEqual(timed.calls[0], 3.45, delta=0.2)
        self.assertGreater(timed.calls[1], 5.0)      # 2 s of new speech plus what came before

    def test_only_new_words_are_kept(self):
        live = LiveTranscriber(FakeTranscribe(), timed_fn=FakeTimed(), context_s=60)
        feed(live, np.concatenate([tone(3.0), silence(0.6)]))
        feed(live, tone(2.4))
        words = live.finish().split()
        self.assertEqual(words, ["w0", "w1", "w2", "w3", "w4", "w5"][:len(words)])
        self.assertEqual(len(words), len(set(words)))

    def test_word_stamped_just_before_the_cut_is_kept(self):
        def timed(audio):   # the new word is stamped 0.1 s before the piece starts
            return [(" old", 1.0)] + ([(" new", 3.35)] if len(audio) / SR > 4 else [])
        live = LiveTranscriber(FakeTranscribe(), timed_fn=timed)
        feed(live, np.concatenate([tone(3.0), silence(0.6)]))
        wait_for(lambda: live._texts)
        feed(live, tone(1.5))
        self.assertEqual(live.finish(), "old new")

    def test_context_is_limited(self):
        timed = FakeTimed()
        live = LiveTranscriber(FakeTranscribe(), timed_fn=timed, context_s=4)
        for _ in range(4):
            feed(live, np.concatenate([tone(3.0), silence(0.6)]))
        live.finish()
        self.assertLess(max(timed.calls), 4 + 3.6 + 0.5)


class WholeRecordingTest(unittest.TestCase):
    def talk(self, timed, whole_wait_s):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake, timed_fn=timed, whole_wait_s=whole_wait_s)
        feed(live, np.concatenate([tone(3.0), silence(0.6)]))
        wait_for(lambda: live._texts)
        feed(live, tone(2.0))
        return live.finish(), fake

    def test_fast_engine_hears_everything_again(self):
        text, fake = self.talk(FakeTimed(), whole_wait_s=4)
        self.assertEqual(text, "chunk1")
        self.assertAlmostEqual(fake.calls[-1][0], 5.6, delta=0.1)

    def test_slow_engine_keeps_the_pieces(self):
        timed = FakeTimed()
        def slow(audio):
            time.sleep(0.3)
            return timed(audio)
        text, fake = self.talk(slow, whole_wait_s=0.2)
        self.assertEqual(fake.calls, [])
        self.assertTrue(text.startswith("w0 w1 w2"))

    def test_single_phrase_heard_once(self):
        fake, timed = FakeTranscribe(), FakeTimed()
        live = LiveTranscriber(fake, timed_fn=timed, whole_wait_s=4)
        feed(live, tone(2.0))
        live.finish()
        self.assertEqual(len(fake.calls) + len(timed.calls), 1)


class BusyComputerTest(unittest.TestCase):
    def test_no_earlier_audio_when_the_engine_is_slow(self):
        timed = FakeTimed()
        def slow(audio):
            time.sleep(0.25)
            return timed(audio)
        live = LiveTranscriber(FakeTranscribe(), timed_fn=slow)
        with mock.patch("flow.streaming.MAX_PHRASE_WORK_S", 0.2):
            for _ in range(3):
                n = len(live._texts)
                feed(live, np.concatenate([tone(3.0), silence(0.6)]))
                wait_for(lambda: len(live._texts) > n)
            live.finish()
        self.assertEqual(len(timed.calls), 3)
        self.assertLess(max(timed.calls[1:]), 3.7)

    def test_previews_stop_when_they_would_be_slow(self):
        fake = FakeTranscribe()
        live = LiveTranscriber(fake, on_text=lambda t: None, preview_s=0.02)
        live._speed = 1.0
        feed(live, tone(5.0))
        time.sleep(0.3)
        self.assertEqual(fake.calls, [])
        live.cancel()
        live.finish()

    def test_speed_follows_the_engine(self):
        def slow(audio, prompt=None):
            time.sleep(0.3)
            return "x"
        live = LiveTranscriber(slow)
        feed(live, np.concatenate([tone(1.6), silence(0.6)]))
        live.finish()
        self.assertAlmostEqual(live._speed, 0.3 / 2.05, delta=0.05)


class ForcedSplitTest(unittest.TestCase):
    def pieces(self, audio):
        timed = FakeTimed()
        live = LiveTranscriber(FakeTranscribe(), timed_fn=timed, context_s=0)
        feed(live, audio)
        live.finish()
        return timed.calls

    def test_no_cut_at_a_tiny_gap(self):   # 60 ms is a gap inside a word, not between words
        self.assertEqual(len(self.pieces(np.concatenate([tone(13), silence(0.06), tone(3)]))), 1)

    def test_cut_at_a_short_pause_after_12s(self):
        self.assertEqual(len(self.pieces(np.concatenate([tone(13), silence(0.3), tone(3)]))), 2)

    def test_cut_anywhere_quiet_after_20s(self):
        self.assertEqual(len(self.pieces(np.concatenate([tone(21), silence(0.06), tone(3)]))), 2)


class NewWordsTest(unittest.TestCase):
    def test_drops_old_words_and_stray_ends(self):
        toks = [(" sat", 1.0), ("ur", 1.3), ("day", 1.9), (".", 2.1), (" Please", 2.6), (" book", 2.9)]
        self.assertEqual(new_words(toks, 1.8), "Please book")

    def test_first_piece_keeps_everything(self):
        self.assertEqual(new_words([(" Hi", 0.1), (".", 0.3)], 0.0), "Hi.")

    def test_nothing_new(self):
        self.assertEqual(new_words([(" Hi", 0.1)], 2.0), "")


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
