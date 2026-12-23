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
from urllib.parse import parse_qs, unquote, urlparse

SITE = Path(__file__).resolve().parent.parent / "dashboard"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8")}
PORT = 5757


def start_dashboard(store, on_config_change, port: int = PORT, recheck=None,
                    status=None, actions=None) -> ThreadingHTTPServer:
    """Start serving in a background thread. on_config_change(cfg) runs after every change.

    recheck(id) -> text re-transcribes a recording with the Accurate model
    (raises LookupError if there is no recording); status() -> dict for the status line.
    actions: {name: fn(body) -> dict} served at POST /api/do/<name> (ValueError -> 400).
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
            url = urlparse(self.path)
            path, query = url.path, parse_qs(url.query)
            if path in FILES:
                name, ctype = FILES[path]
                return self._send(200, (SITE / name).read_bytes(), ctype)
            if path == "/api/overview":  # everything Home shows, in one trip
                return self._json({"config": store.load_config(), "stats": store.stats(),
                                   "recent": store.history(limit=4),
                                   "status": status() if status else {}})
            if path == "/api/export":
                return self._send(200, store.export_text().encode("utf-8"),
                                  "text/plain; charset=utf-8")
            if path == "/api/stats":
                return self._json(store.stats())
            if path == "/api/history":
                try:
                    limit = min(5000, max(1, int(query.get("limit", ["200"])[0])))
                except ValueError:
                    limit = 200
                return self._json(store.history(limit, query.get("q", [""])[0]))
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
            m = re.fullmatch(r"/api/do/([a-z_]+)", path)
            if m:
                return self._action(m.group(1))
            if path != "/api/fix":
                return self._err(404, "not found")
            try:
                b = self._body()
                cfg = store.add_fix(b.get("wrong", ""), b.get("right", ""))
            except (ValueError, json.JSONDecodeError, AttributeError) as e:
                return self._err(400, str(e))
            self._changed(cfg)
            self._json(cfg)

        def _action(self, name):
            fn = (actions or {}).get(name)
            if fn is None:
                return self._err(404, "not found")
            try:
                return self._json(fn(self._body()) or {})
            except (ValueError, json.JSONDecodeError) as e:
                return self._err(400, str(e))
            except Exception as e:  # noqa: BLE001
                print(f"[flow] {name} failed: {e}")
                return self._err(500, f"{name} failed: {e}")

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
            path = urlparse(self.path).path
            if path == "/api/history":
                store.clear_history()
                return self._json({"ok": True})
            m = re.fullmatch(r"/api/history/([^/]+)", path)
            if not m:
                return self._err(404, "not found")
            if store.delete_history(unquote(m.group(1))):
                return self._json({"ok": True})
            self._err(404, "not found")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
