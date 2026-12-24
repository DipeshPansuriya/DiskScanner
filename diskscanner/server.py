"""Loopback-only web server. Host check on everything, per-run token on every API call."""
import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import report, scan

STATIC = Path(__file__).parent / "static"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}


def show_in_finder(path):
    subprocess.run(["open", "-R", path], check=False, timeout=30)


class App:
    def __init__(self, root, data_dir, home, workers, reveal=show_in_finder):
        self.root, self.data_dir, self.home, self.workers = root, data_dir, home, workers
        self.reveal = reveal
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.tree = None
        self.state = {"state": "idle", "progress": {"files": 0, "bytes": 0}}
        self.disk = report.disk_info()
        self.started = 0

    def start_scan(self):
        with self.lock:
            if self.state["state"] == "scanning":
                return
            self.state = {"state": "scanning", "progress": {"files": 0, "bytes": 0}}
            self.started = time.monotonic()
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        try:
            tree = scan.scan(self.root, workers=self.workers,
                             progress=lambda p: self.state.update(progress=p))
            seconds = time.monotonic() - self.started
            disk = report.disk_info()
            report.save_snapshot(tree, self.data_dir)
            self.tree, self.disk = tree, disk
            self.state.update(state="done", seconds=round(seconds, 1))
        except Exception as e:  # shown on the page, not lost in a thread
            self.state.update(state="error", error=f"{type(e).__name__}: {e}")

    def status(self):
        out = dict(self.state, disk=self.disk)
        if out["state"] == "scanning":
            out["seconds"] = round(time.monotonic() - self.started, 1)
        tree = self.tree
        if tree:
            data = next((v["bytes"] for v in self.disk["volumes"] if v["data"]), None)
            out.update(measured=tree.total[0], files=tree.files[0],
                       data_gap=None if data is None else data - tree.total[0],
                       denied=[report.display(p) for p in sorted(tree.denied)])
        return out

    def rows(self, i):
        tree = self.tree
        whole = tree.total[i] or 1
        rows = [{"id": k, "name": tree.names[k], "bytes": tree.total[k], "dir": True,
                 "denied": False, "empty": not tree.kids[k] and not tree.total[k]}
                for k in tree.kids[i]]
        denied = set(tree.denied)
        for r in rows:
            r["denied"] = tree.path(r["id"]) in denied
        big = [(n, s) for d, n, s in tree.big if d == i]
        rows += [{"id": i, "name": n, "file": n, "bytes": s, "dir": False} for n, s in big]
        rest = tree.own[i] - sum(s for _, s in big)
        if rest > 0:
            rows.append({"id": i, "name": "Smaller files", "bytes": rest, "dir": False})
        for r in rows:
            r["percent"] = round(100 * r["bytes"] / whole, 1)
        return {"path": report.display(tree.path(i)), "bytes": tree.total[i],
                "rows": sorted(rows, key=lambda r: -r["bytes"])}

    def biggest(self, top=50):
        big = sorted(self.tree.big, key=lambda x: -x[2])[:top]
        return [{"id": d, "file": n, "bytes": s,
                 "path": report.display(os.path.join(self.tree.path(d), n))} for d, n, s in big]

    def target(self, body):
        """Only things found by the scan can be shown, never a path sent by the page."""
        tree = self.tree
        i = body.get("id")
        if not tree or type(i) is not int or not 0 <= i < len(tree.names):
            raise ValueError("unknown item")
        name = body.get("file")
        if name is None:
            return tree.path(i)
        if not any(d == i and n == name for d, n, _ in tree.big):
            raise ValueError("unknown item")
        return os.path.join(tree.path(i), name)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, kind="application/json"):
        if kind == "application/json":
            body = json.dumps(body).encode("utf-8", "replace")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, path):
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        if not path.startswith("/api/"):
            return True
        sent = self.headers.get("X-Token", "").encode("latin-1", "replace")
        return secrets.compare_digest(sent, self.server.app.token.encode())

    def do_GET(self):
        app = self.server.app
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not self.allowed(url.path):
            return self.send(403, {"error": "forbidden"})
        if url.path in PAGES:
            name, kind = PAGES[url.path]
            return self.send(200, (STATIC / name).read_bytes(), kind)
        if url.path == "/api/status":
            return self.send(200, app.status())
        if url.path == "/api/snapshots":
            return self.send(200, {"snapshots": report.list_snapshots(app.data_dir)})
        if not app.tree:
            return self.send(409, {"error": "scan first"})
        try:
            if url.path == "/api/tree":
                i = int(query["id"])
                app.target({"id": i})
                return self.send(200, app.rows(i))
            if url.path == "/api/groups":
                return self.send(200, {"groups": report.groups(app.tree, app.home)})
            if url.path == "/api/biggest":
                return self.send(200, {"files": app.biggest()})
            if url.path == "/api/diff":
                rows = report.diff(app.tree, report.load_snapshot(app.data_dir, query["since"]))
                for r in rows:
                    r["id"] = app.tree.find(r["path"])
                    r["path"] = report.display(r["path"])
                return self.send(200, {"rows": rows})
        except (KeyError, ValueError, OSError):
            return self.send(400, {"error": "bad request"})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        app = self.server.app
        path = urlsplit(self.path).path
        if not self.allowed(path):
            return self.send(403, {"error": "forbidden"})
        if path == "/api/scan":
            app.start_scan()
            return self.send(200, {})
        if path == "/api/reveal":
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 10_000)
                app.reveal(app.target(json.loads(self.rfile.read(length))))
            except (ValueError, AttributeError):
                return self.send(400, {"error": "unknown item"})
            return self.send(200, {})
        self.send(404, {"error": "not found"})


def make_server(app, port=0):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.app = app
    return httpd
