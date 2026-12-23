"""The dictation pipeline in main.py, with the engine, paste and files faked."""
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import main
from flow.store import Store

AUDIO = np.full(32000, 0.1, np.float32)


class Engine:
    def __init__(self, text="hello there.", error=None):
        self.text, self.error = text, error

    def transcribe(self, audio, prompt=None):
        if self.error:
            raise self.error
        return self.text


class ProcessTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "config.json").write_text('{"hotkey": "f8"}', encoding="utf-8")
        a = self.app = main.App.__new__(main.App)
        a.store = Store(self.dir)
        a.cfg = a.store.save_config({"learn_from_edits": False})
        a.use_accurate, a.screen, a.hint, a.busy = False, None, "", True
        a.app, a.last_text, a.dictation_no, a.said = "WhatsApp", "", 1, []
        a._acc_busy = threading.Lock()
        a.ui = lambda *m: a.said.append(m)
        a.engine = Engine()
        patch = mock.patch.object(main, "insert_text")
        self.insert = patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def set(self, **patch):
        self.app.cfg = self.app.store.save_config(patch)

    def typed(self):
        return self.insert.call_args.args[0]

    def test_types_and_saves(self):
        self.app._process(AUDIO)
        h = self.app.store.history()[0]
        self.assertEqual((self.typed(), h["text"], h["app"], h["has_audio"]),
                         ("Hello there.", "Hello there.", "WhatsApp", True))
        self.assertFalse(self.app.busy)

    def test_engine_failure_keeps_the_recording(self):
        self.app.engine = Engine(error=RuntimeError("boom"))
        self.app._process(AUDIO)
        self.insert.assert_not_called()
        h = self.app.store.history()[0]
        self.assertTrue(h["failed"] and h["has_audio"])
        self.assertFalse(self.app.busy)

    def test_history_off_saves_nothing(self):
        self.set(save_history=False)
        self.app._process(AUDIO)
        self.app.engine = Engine(error=RuntimeError("boom"))
        self.app._process(AUDIO)
        self.assertEqual(self.app.store.history(), [])
        self.assertFalse((self.dir / "recordings").exists())

    def test_chat_style_and_press_enter(self):
        self.set(chat_style=True, press_enter=True)
        self.app.engine = Engine("on my way. press enter.")
        self.app._process(AUDIO)
        self.assertEqual(self.typed(), "On my way")
        self.assertTrue(self.insert.call_args.kwargs["press_enter"])

    def test_chat_style_only_in_chats(self):
        self.set(chat_style=True)
        self.app.app = "Word"
        self.app._process(AUDIO)
        self.assertEqual(self.typed(), "Hello there.")


if __name__ == "__main__":
    unittest.main()
