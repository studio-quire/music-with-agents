"""The listening room's server: the app, the pieces' snapshots, and the marks, saved as they're made.

    python server.py [--port 8483] [--host 127.0.0.1]

It listens on 127.0.0.1 only unless told otherwise, and it has no login: anyone who can reach the port can read
every piece and write marks. Another website open in the same browser can't: a change is taken only from the app's
own page. The app writes only the listener's own marks; other authors' are read-only to it.
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib  # noqa: E402

WRITE = threading.Lock()   # one change to the marks at a time
WEB = os.path.join(lib.HERE, "web")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml",
         ".json": "application/json", ".opus": "audio/ogg", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; font-src 'self'; "
       "connect-src 'self'; media-src 'self' blob:; base-uri 'none'; form-action 'none'")
SNAPSHOT = re.compile(r"^/v/([a-z0-9_-]+)/(v[0-9]+)/(notes\.json|audio\.opus)$")
MARK = re.compile(r"^/api/marks/([a-z0-9]{6,16})$")


def library():
    out = []
    for piece in lib.pieces():
        vs = lib.versions(piece)
        counts = {}
        for m in lib.marks(piece):
            c = counts.setdefault(m["version"], {"listener": 0, "others": {}})
            if m["by"] == lib.LISTENER:
                c["listener"] += 1
            else:
                c["others"][m["by"]] = c["others"].get(m["by"], 0) + 1
        out.append({"piece": piece, "title": vs[-1]["title"],
                    "versions": [{**v, "marks": counts.get(v["version"], {"listener": 0, "others": {}})} for v in vs]})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "listening-room"

    def log_message(self, fmt, *args):
        if os.environ.get("ROOM_LOG"):
            super().log_message(fmt, *args)

    def send(self, code, body, ctype="application/json", cache="no-store"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.send_header("cache-control", cache)
        self.send_header("x-content-type-options", "nosniff")
        self.send_header("content-security-policy", CSP)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("content-length") or 0)
        if n > 1_000_000:
            raise ValueError("too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def file(self, path, cache="no-cache"):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self.send(404, {"error": "not found"})
        ctype = TYPES.get(os.path.splitext(path)[1]) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.send(200, data, ctype, cache)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlparse(self.path)
        p = url.path
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if p == "/api/library":
                return self.send(200, {"pieces": library()})
            if p == "/api/marks":
                return self.send(200, {"marks": lib.marks(q.get("piece", ""), q.get("version"))})
            m = SNAPSHOT.match(p)
            if m:
                # a version never changes once exported, so the browser may keep it
                return self.file(os.path.join(lib.version_dir(m[1], m[2]), m[3]), "max-age=31536000, immutable")
        except KeyError as e:
            return self.send(404, {"error": str(e)})
        rel = "index.html" if p in ("/", "") else p.lstrip("/")
        full = os.path.normpath(os.path.join(WEB, rel))
        if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
            return self.send(404, {"error": "not found"})
        self.file(full)

    def change(self, fn):
        """A change to the marks: one at a time, and any failure answered rather than dropping the connection."""
        origin = self.headers.get("origin")
        if origin and urlparse(origin).netloc != self.headers.get("host"):
            # any web page open in the same browser can send a POST here, and an agent reads these marks as the listener's
            return self.send(403, {"error": "marks can only be changed from the app's own page"})
        try:
            with WRITE:
                return fn()
        except KeyError as e:
            return self.send(404, {"error": str(e).strip("'")})
        except (ValueError, TypeError) as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/marks":
            return self.send(404, {"error": "not found"})

        def create():
            b = self.body()
            m = lib.make_mark(b.get("piece", ""), b.get("version", ""), lib.LISTENER, b.get("kind"), b.get("text", ""),
                              place=b.get("place"), ends=b.get("ends"))
            return self.send(200, lib.save_mark(m))
        self.change(create)

    def do_PUT(self):
        m = MARK.match(urlparse(self.path).path)
        if not m:
            return self.send(404, {"error": "not found"})

        def update():
            b = self.body()
            mark = lib.get_mark(b.get("piece", ""), m[1])
            if mark["by"] != lib.LISTENER:
                return self.send(403, {"error": "only your own marks can be changed here"})
            if "text" in b:
                mark["text"] = str(b["text"])[:20000]
            if "kind" in b:
                lib.apply_shape(mark, b["kind"], b.get("place"), b.get("ends"))
            mark["edited"] = lib.now_iso()
            return self.send(200, lib.save_mark(mark))
        self.change(update)

    def do_DELETE(self):
        url = urlparse(self.path)
        m = MARK.match(url.path)
        piece = parse_qs(url.query).get("piece", [""])[0]
        if not m:
            return self.send(404, {"error": "not found"})

        def remove():
            if lib.get_mark(piece, m[1])["by"] != lib.LISTENER:
                return self.send(403, {"error": "only your own marks can be removed here"})
            lib.delete_mark(piece, m[1])
            return self.send(200, {"ok": True})
        self.change(remove)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8483)))
    ap.add_argument("--host", default="127.0.0.1", help="another address (0.0.0.0, a LAN or VPN address) opens it to that "
                    "network, with no login")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"listening room on http://{a.host}:{a.port}/ (data in {lib.DATA})", flush=True)
    srv.serve_forever()
