import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from flow.store import Store, word_diff

BASE_CFG = {"hotkey": "ctrl+windows", "remove_fillers": True, "keep_recordings": 2,
            "replacements": {"open ai": "OpenAI"}, "snippets": {}, "vocabulary": []}


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "config.json").write_text(json.dumps(BASE_CFG), encoding="utf-8")
        self.store = Store(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- config ----
    def test_save_config_merges(self):
        cfg = self.store.save_config({"sound_cues": False})
        self.assertFalse(cfg["sound_cues"])
        self.assertEqual(self.store.load_config()["hotkey"], "ctrl+windows")

    def test_bad_config_rejected_and_file_unchanged(self):
        before = (self.dir / "config.json").read_text(encoding="utf-8")
        for patch in ({"nope": 1}, {"sound_cues": "yes"}, {"replacements": {"a": 3}},
                      {"engine": "cloud"}, {"keep_recordings": -1}, {"hotkey": ""}):
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    self.store.save_config(patch)
        self.assertEqual((self.dir / "config.json").read_text(encoding="utf-8"), before)

    def test_about_me_and_auto_recheck_settings(self):
        cfg = self.store.load_config()
        self.assertEqual(cfg["about_me"], "")
        self.assertTrue(cfg["auto_recheck"])
        self.assertEqual(cfg["auto_recheck_s"], 15)
        cfg = self.store.save_config({"about_me": "I'm Dilshad.", "auto_recheck": False,
                                      "auto_recheck_s": 20})
        self.assertEqual(cfg["about_me"], "I'm Dilshad.")
        for patch in ({"about_me": 3}, {"about_me": "x" * 2001}, {"auto_recheck": "yes"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.store.save_config(patch)

    def test_hotkey_must_exist(self):
        self.assertEqual(self.store.save_config({"hotkey": "right ctrl"})["hotkey"], "right ctrl")
        with self.assertRaises(ValueError):
            self.store.save_config({"hotkey": "ctrl+banana"})

    def test_failed_dictation_is_kept_and_can_be_recovered(self):
        rec = self.store.append_history("", "", 2, 0, np.ones(1600, np.float32) * .1, failed=True)
        self.assertTrue(self.store.history()[0]["failed"])
        self.assertEqual(self.store.stats()["all"]["count"], 0)
        self.store.set_accurate(rec["id"], "Hello there.")
        h = self.store.history()[0]
        self.assertEqual((h["text"], h.get("failed")), ("Hello there.", None))

    def test_app_name_saved(self):
        self.store.append_history("hi", "Hi", 1, 0.1, app="Slack")
        self.assertEqual(self.store.history()[0]["app"], "Slack")
        self.assertEqual(self.store.stats()["apps"], [{"app": "Slack", "count": 1}])

    def test_history_search_and_limit(self):
        for i in range(5):
            self.store.append_history(f"note {i}", f"Note {i}", 1, 0.1)
        self.assertEqual([h["text"] for h in self.store.history(limit=2)], ["Note 4", "Note 3"])
        self.assertEqual([h["text"] for h in self.store.history(limit=2, q="NOTE 1")], ["Note 1"])

    def test_clear_history(self):
        self.store.append_history("a", "A", 1, 0.1, np.ones(1600, np.float32) * .1)
        self.store.clear_history()
        self.assertEqual(self.store.history(), [])
        self.assertEqual(list((self.dir / "recordings").glob("*.wav")), [])

    def test_export_text(self):
        self.store.append_history("hi", "Hi there.", 1, 0.1)
        self.assertIn("Hi there.", self.store.export_text())

    def test_streak_and_speed(self):
        now = datetime(2026, 12, 24, 12)
        rows = [{"time": (now - timedelta(days=d)).isoformat(), "raw": "x", "text": "one two three four",
                 "audio_s": 2, "proc_s": 1} for d in (3, 1, 0)]
        (self.dir / "history.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        s = self.store.stats(now)
        self.assertEqual(s["streak"], 2)
        self.assertEqual(s["wpm"], 120)

    def test_add_fix(self):
        self.store.add_fix("  Acclimation ", "recognition")
        self.assertEqual(self.store.load_config()["replacements"]["acclimation"], "recognition")
        with self.assertRaises(ValueError):
            self.store.add_fix("", "x")

    def test_creates_config_from_example(self):
        (self.dir / "config.json").unlink()
        (self.dir / "config.example.json").write_text(json.dumps({"hotkey": "f8"}), encoding="utf-8")
        self.assertEqual(Store(self.dir).load_config()["hotkey"], "f8")
        self.assertTrue((self.dir / "config.json").exists())

    def test_add_learned(self):
        cfg = self.store.add_learned(" The Chat ", "Tejas")
        self.assertEqual(cfg["learned"], {"the chat": "Tejas"})
        self.assertTrue(cfg["learn_from_edits"])
        self.assertTrue(cfg["use_screen_words"])
        with self.assertRaises(ValueError):
            self.store.add_learned("x", "")
        with self.assertRaises(ValueError):
            self.store.save_config({"learned": ["not", "a", "map"]})

    # ---- accurate mode ----
    def test_mode_and_fixes_saved(self):
        self.store.append_history("pre anka", "Priyanka", 1.0, 0.2, mode="fast",
                                  fixes=[("pre anka", "Priyanka")])
        h = self.store.history()[0]
        self.assertEqual(h["mode"], "fast")
        self.assertEqual(h["fixes"], [["pre anka", "Priyanka"]])
        self.store.save_config({"mode": "accurate", "accurate_model": "small.en"})
        with self.assertRaises(ValueError):
            self.store.save_config({"mode": "turbo"})

    def test_set_accurate(self):
        rec = self.store.append_history("one", "One.", 1.0, 0.2)
        self.assertTrue(self.store.set_accurate(rec["id"], "Won."))
        self.assertEqual(self.store.history()[0]["accurate"], "Won.")
        self.assertFalse(self.store.set_accurate("20990101-000000-abcdef", "x"))

    def test_load_audio(self):
        audio = (np.sin(np.arange(16000) / 10) * 0.5).astype(np.float32)
        rec = self.store.append_history("a", "A.", 1.0, 0.1, audio)
        out = self.store.load_audio(rec["id"])
        self.assertEqual(out.dtype, np.float32)
        self.assertEqual(len(out), 16000)
        self.assertLess(float(np.max(np.abs(out - audio))), 0.001)
        self.assertIsNone(self.store.load_audio("nope"))

    # ---- history ----
    def test_append_and_read_newest_first(self):
        a = self.store.append_history("one", "One.", 1.0, 0.2)
        b = self.store.append_history("two", "Two.", 1.0, 0.3)
        self.assertNotEqual(a["id"], b["id"])
        ids = [h["id"] for h in self.store.history()]
        self.assertEqual(ids, [b["id"], a["id"]])

    def test_corrupt_line_skipped(self):
        self.store.append_history("one", "One.", 1.0, 0.2)
        with open(self.dir / "history.jsonl", "a", encoding="utf-8") as f:
            f.write("{not json\n")
        self.store.append_history("two", "Two.", 1.0, 0.2)
        self.assertEqual(len(self.store.history()), 2)

    def test_old_entries_without_id_get_one(self):
        (self.dir / "history.jsonl").write_text(
            json.dumps({"time": "2026-12-13T03:33:58", "raw": "x", "text": "X", "audio_s": 1,
                        "proc_s": 0.1}) + "\n", encoding="utf-8")
        h = self.store.history()
        self.assertTrue(h[0]["id"])
        self.store.delete_history(h[0]["id"])
        self.assertEqual(self.store.history(), [])

    def test_recordings_saved_and_pruned(self):
        audio = np.zeros(1600, np.float32)
        ids = [self.store.append_history("a", "A", 0.1, 0.1, audio)["id"] for _ in range(3)]
        self.assertIsNone(self.store.audio_path(ids[0]))       # pruned (keep 2)
        self.assertTrue(self.store.audio_path(ids[2]).exists())
        self.assertEqual([h["has_audio"] for h in self.store.history()], [True, True, False])

    def test_delete_removes_audio(self):
        e = self.store.append_history("a", "A", 0.1, 0.1, np.zeros(1600, np.float32))
        self.store.delete_history(e["id"])
        self.assertIsNone(self.store.audio_path(e["id"]))

    def test_audio_path_rejects_traversal(self):
        self.assertIsNone(self.store.audio_path("../config"))

    def test_stats(self):
        now = datetime(2026, 12, 13, 12, 0)
        rows = [(now, "one two three four", 2.0, 0.4), (now - timedelta(days=3), "five six", 1.0, 0.6),
                (now - timedelta(days=30), "seven", 1.0, 0.2)]
        with open(self.dir / "history.jsonl", "w", encoding="utf-8") as f:
            for t, text, a, p in rows:
                f.write(json.dumps({"time": t.isoformat(timespec="seconds"), "raw": "open ai " + text,
                                    "text": text, "audio_s": a, "proc_s": p}) + "\n")
        s = self.store.stats(now)
        self.assertEqual((s["today"]["count"], s["today"]["words"]), (1, 4))
        self.assertEqual((s["week"]["count"], s["week"]["words"]), (2, 6))
        self.assertEqual((s["all"]["count"], s["all"]["words"]), (3, 7))
        self.assertAlmostEqual(s["avg_wait_s"], 0.4, places=2)
        self.assertEqual(len(s["days"]), 7)
        self.assertEqual(s["days"][-1]["words"], 4)
        self.assertEqual(s["fix_hits"], [{"wrong": "open ai", "right": "OpenAI", "count": 3}])


class WordDiffTest(unittest.TestCase):
    def test_marks_removed_and_added(self):
        d = word_diff("um I want to meet tuesday no wait wednesday", "I want to meet Wednesday.")
        dels = [x["w"] for x in d if x["op"] == "del"]
        self.assertIn("um", dels)
        self.assertIn("tuesday", dels)
        self.assertEqual(" ".join(x["w"] for x in d if x["op"] != "del"), "I want to meet Wednesday.")


if __name__ == "__main__":
    unittest.main()
