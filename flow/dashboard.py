"""Local dashboard: a tiny web server inside Flow at http://localhost:5757.

Only this computer can reach it (bound to 127.0.0.1). Other websites open in
your browser can't change anything: every change needs the X-Flow header,
which a cross-site page cannot send without the server's permission, and
requests must use a localhost Host name (stops DNS-rebinding tricks).
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

PAGE = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"
PORT = 5757


def start_dashboard(store, on_config_change, port: int = PORT, recheck=None,
                    status=None) -> ThreadingHTTPServer:
    """Start serving in a background thread. on_config_change(cfg) runs after every change.

    recheck(id) -> text re-transcribes a recording with the Accurate model
    (raises LookupError if there is no recording); status() -> dict for the status line.
    """

    class Handler(BaseHTTPRequestHandler):
        server_version = "Flow"

        def log_message(self, *args):  # keep the console quiet
            pass

        # ---- helpers ----
        def _send(self, status, body=b"", ctype="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, status=200):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _err(self, status, msg):
            self._json({"error": msg}, status)

        def _host_ok(self):
            port_ = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"localhost:{port_}", f"127.0.0.1:{port_}")

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def _guard(self, write):
            if not self._host_ok():
                self._err(403, "forbidden host")
                return False
            if write and self.headers.get("X-Flow") != "1":
                self._err(403, "missing X-Flow header")
                return False
            return True

        def _changed(self, cfg):
            try:
                on_config_change(cfg)
            except Exception as e:  # noqa: BLE001
                print(f"[flow] applying settings failed: {e}")

        # ---- routes ----
        def do_GET(self):
            if not self._guard(write=False):
                return
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/stats":
                return self._json(store.stats())
            if path == "/api/history":
                return self._json(store.history())
            if path == "/api/config":
                return self._json(store.load_config())
            if path == "/api/about_terms":
                from flow.sounds import about_terms
                return self._json({"terms": about_terms(store.load_config().get("about_me", ""))})
            if path == "/api/status":
                return self._json(status() if status else {})
            m = re.fullmatch(r"/audio/([^/]+)\.wav", path)
            if m:
                p = store.audio_path(unquote(m.group(1)))
                if p:
                    return self._send(200, p.read_bytes(), "audio/wav")
            self._err(404, "not found")

        def do_PUT(self):
            if not self._guard(write=True):
                return
            if urlparse(self.path).path != "/api/config":
                return self._err(404, "not found")
            try:
                cfg = store.save_config(self._body())
            except (ValueError, json.JSONDecodeError) as e:
                return self._err(400, str(e))
            self._changed(cfg)
            self._json(cfg)

        def do_POST(self):
            if not self._guard(write=True):
                return
            path = urlparse(self.path).path
            m = re.fullmatch(r"/api/recheck/([^/]+)", path)
            if m:
                return self._recheck(unquote(m.group(1)))
            if path != "/api/fix":
                return self._err(404, "not found")
            try:
                b = self._body()
                cfg = store.add_fix(b.get("wrong", ""), b.get("right", ""))
            except (ValueError, json.JSONDecodeError, AttributeError) as e:
                return self._err(400, str(e))
            self._changed(cfg)
            self._json(cfg)

        def _recheck(self, rid):
            if recheck is None:
                return self._err(503, "re-check is not available")
            try:
                return self._json({"accurate": recheck(rid)})
            except LookupError as e:
                return self._err(404, str(e) or "no recording")
            except Exception as e:  # noqa: BLE001
                print(f"[flow] re-check failed: {e}")
                return self._err(500, f"re-check failed: {e}")

        def do_DELETE(self):
            if not self._guard(write=True):
                return
            m = re.fullmatch(r"/api/history/([^/]+)", urlparse(self.path).path)
            if not m:
                return self._err(404, "not found")
            if store.delete_history(unquote(m.group(1))):
                return self._json({"ok": True})
            self._err(404, "not found")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
