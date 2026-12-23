import http.client
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from flow.dashboard import start_dashboard
from flow.store import Store


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "config.json").write_text(json.dumps(
            {"hotkey": "ctrl+windows", "replacements": {}, "snippets": {}, "vocabulary": []}),
            encoding="utf-8")
        self.store = Store(self.dir)
        self.changes = []
        self.server = start_dashboard(self.store, self.changes.append, port=0)
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def req(self, method, path, body=None, host=None, flow=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": host or f"localhost:{self.port}"}
        if flow:
            headers["X-Flow"] = "1"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        out = r.status, r.read(), r.getheader("Content-Type")
        c.close()
        return out

    def test_page_served(self):
        status, body, ctype = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"Flow", body)

    def test_stats_and_history(self):
        self.store.append_history("um hello", "Hello.", 1.0, 0.3)
        status, body, _ = self.req("GET", "/api/stats")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["all"]["count"], 1)
        status, body, _ = self.req("GET", "/api/history")
        self.assertEqual(json.loads(body)[0]["text"], "Hello.")

    def test_put_config(self):
        status, body, _ = self.req("PUT", "/api/config", {"sound_cues": False})
        self.assertEqual(status, 200)
        self.assertFalse(self.store.load_config()["sound_cues"])
        self.assertEqual(len(self.changes), 1)

    def test_put_bad_config_400(self):
        status, body, _ = self.req("PUT", "/api/config", {"sound_cues": "maybe"})
        self.assertEqual(status, 400)
        self.assertIn("sound_cues", json.loads(body)["error"])

    def test_write_without_header_forbidden(self):
        status, _, _ = self.req("PUT", "/api/config", {"sound_cues": False}, flow=False)
        self.assertEqual(status, 403)

    def test_wrong_host_forbidden(self):
        status, _, _ = self.req("GET", "/api/stats", host="evil.example:5757")
        self.assertEqual(status, 403)

    def test_fix(self):
        status, _, _ = self.req("POST", "/api/fix", {"wrong": "acclimation", "right": "recognition"})
        self.assertEqual(status, 200)
        self.assertEqual(self.store.load_config()["replacements"]["acclimation"], "recognition")

    def test_delete_history_and_audio(self):
        e = self.store.append_history("a", "A", 0.1, 0.1, np.zeros(1600, np.float32))
        status, body, ctype = self.req("GET", f"/audio/{e['id']}.wav")
        self.assertEqual((status, ctype), (200, "audio/wav"))
        self.assertTrue(body.startswith(b"RIFF"))
        status, _, _ = self.req("DELETE", f"/api/history/{e['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(self.store.history(), [])

    def test_audio_traversal_404(self):
        for p in ("/audio/../config.json", "/audio/..%2Fconfig.wav", "/audio/nope.wav"):
            with self.subTest(p=p):
                self.assertEqual(self.req("GET", p)[0], 404)


class RecheckStatusTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "config.json").write_text(json.dumps({"hotkey": "f8"}), encoding="utf-8")
        self.store = Store(self.dir)
        self.asked = []

        def recheck(rid):
            self.asked.append(rid)
            if rid == "missing":
                raise LookupError("no recording")
            return "Accurate text."

        self.server = start_dashboard(self.store, lambda c: None, port=0, recheck=recheck,
                                      status=lambda: {"mode": "fast", "learned": 2},
                                      actions={"pause": self.pause, "boom": self.boom})
        self.plain = start_dashboard(self.store, lambda c: None, port=0)
        self.port = self.server.server_address[1]

    def tearDown(self):
        for s in (self.server, self.plain):
            s.shutdown()
            s.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def req(self, method, path, port=None, flow=True, body=None):
        port = port or self.port
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        headers = {"Host": f"localhost:{port}"}
        if flow:
            headers["X-Flow"] = "1"
        c.request(method, path, body=json.dumps(body) if body else None, headers=headers)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def pause(self, body):
        return {"paused": body.get("on")}

    def boom(self, body):
        raise ValueError("no such microphone")

    def test_actions(self):
        self.assertEqual(self.req("POST", "/api/do/pause", body={"on": True}), (200, {"paused": True}))
        self.assertEqual(self.req("POST", "/api/do/boom"), (400, {"error": "no such microphone"}))
        self.assertEqual(self.req("POST", "/api/do/nope")[0], 404)
        self.assertEqual(self.req("POST", "/api/do/pause", flow=False)[0], 403)

    def test_overview_has_everything_the_home_page_needs(self):
        status, o = self.req("GET", "/api/overview")
        self.assertEqual(status, 200)
        self.assertEqual(set(o), {"config", "stats", "recent", "status"})

    def test_history_search_and_clear(self):
        self.store.append_history("a", "Apple", 1, 0.1)
        self.store.append_history("b", "Banana", 1, 0.1)
        self.assertEqual([h["text"] for h in self.req("GET", "/api/history?q=app&limit=5")[1]], ["Apple"])
        self.assertEqual(self.req("DELETE", "/api/history", flow=False)[0], 403)
        self.assertEqual(self.req("DELETE", "/api/history")[0], 200)
        self.assertEqual(self.req("GET", "/api/history")[1], [])

    def test_only_known_page_files_are_served(self):
        for path, code in (("/app.css", 200), ("/app.js", 200), ("/config.json", 404), ("/../config.json", 404)):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.request("GET", path, headers={"Host": f"localhost:{self.port}"})
            self.assertEqual(c.getresponse().status, code, path)
            c.close()

    def test_status(self):
        self.assertEqual(self.req("GET", "/api/status"), (200, {"mode": "fast", "learned": 2}))

    def test_about_terms(self):
        self.store.save_config({"about_me": "I'm Dilshad from SRM University."})
        self.assertEqual(self.req("GET", "/api/about_terms"),
                         (200, {"terms": ["Dilshad", "SRM University"]}))

    def test_recheck(self):
        self.assertEqual(self.req("POST", "/api/recheck/20261213-075626-aae5ce"),
                         (200, {"accurate": "Accurate text."}))
        self.assertEqual(self.asked, ["20261213-075626-aae5ce"])

    def test_recheck_needs_header(self):
        self.assertEqual(self.req("POST", "/api/recheck/abc", flow=False)[0], 403)
        self.assertEqual(self.asked, [])

    def test_recheck_missing_recording(self):
        self.assertEqual(self.req("POST", "/api/recheck/missing")[0], 404)

    def test_recheck_unavailable(self):
        self.assertEqual(self.req("POST", "/api/recheck/abc", port=self.plain.server_address[1])[0], 503)


if __name__ == "__main__":
    unittest.main()
