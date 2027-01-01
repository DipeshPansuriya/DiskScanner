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

from . import report, scan, suggest

STATIC = Path(__file__).parent / "static"
PAGES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


VERSION = 3


def show_in_finder(path):
    subprocess.run(["/usr/bin/open", "-R", path], check=False, timeout=30)


def open_trash_window():
    subprocess.run(
        ["/usr/bin/open", os.path.expanduser("~/.Trash")], check=False, timeout=30
    )


class App:
    def __init__(
        self,
        root,
        data_dir,
        home,
        workers,
        bin,
        reveal=show_in_finder,
        open_trash=open_trash_window,
    ):
        self.root, self.data_dir, self.home, self.workers = (
            root,
            data_dir,
            home,
            workers,
        )
        self.reveal, self.open_trash, self.bin = reveal, open_trash, bin
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.tree = None
        self.state = {"state": "idle", "progress": {"files": 0, "bytes": 0}}
        self.disk = report.disk_info()
        self.started = 0
        self.suggest_minimum = suggest.MINIMUM
        self.found = (None, None)  # (the scan it was worked out for, the suggestions)
        self.finding = threading.Lock()

    def start_scan(self):
        with self.lock:
            if self.state["state"] == "scanning":
                return
            self.state = {"state": "scanning", "progress": {"files": 0, "bytes": 0}}
            self.started = time.monotonic()
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        try:
            tree = scan.scan(
                self.root,
                workers=self.workers,
                progress=lambda p: self.state.update(progress=p),
            )
            seconds = time.monotonic() - self.started
            disk = report.disk_info()
            report.save_snapshot(tree, self.data_dir)
            self.tree, self.disk = tree, disk
            self.state.update(state="done", seconds=round(seconds, 1))
        except Exception as e:  # noqa: BLE001 - shown on the page, not lost in a thread
            self.state.update(state="error", error=f"{type(e).__name__}: {e}")

    def status(self):
        out = dict(self.state, disk=self.disk, version=VERSION)
        if out["state"] == "scanning":
            out["seconds"] = round(time.monotonic() - self.started, 1)
        tree = self.tree
        if tree:
            data = next((v["bytes"] for v in self.disk["volumes"] if v["data"]), None)
            out.update(
                measured=tree.total[0],
                files=tree.files[0],
                data_gap=None if data is None else data - tree.total[0],
                denied=[report.display(p) for p in sorted(tree.denied)],
            )
        return out

    def item(self, i, name=None, **more):
        """One row for the page, with why it cannot be moved (if it cannot)."""
        path = report.display(self.tree.path(i))
        if name is not None:
            path = os.path.join(path, name)
        return dict(more, id=i, file=name, path=path, lock=self.bin.guard.reason(path))

    def rows(self, i):
        tree = self.tree
        whole = tree.total[i] or 1
        denied = set(tree.denied)
        rows = [
            self.item(
                k,
                name=None,
                name_=tree.names[k],
                bytes=tree.total[k],
                dir=True,
                denied=tree.path(k) in denied,
                empty=not tree.kids[k] and not tree.total[k],
            )
            for k in tree.kids[i]
        ]
        big = [(n, s) for d, n, s in tree.big if d == i]
        rows += [self.item(i, n, name_=n, bytes=s, dir=False) for n, s in big]
        rest = tree.own[i] - sum(s for _, s in big)
        if rest > 0:
            rows.append(
                {
                    "name_": "Smaller files",
                    "bytes": rest,
                    "dir": False,
                    "aggregate": True,
                }
            )
        for r in rows:
            r["name"] = r.pop("name_")
            r["percent"] = round(100 * r["bytes"] / whole, 1)
        crumbs, k = [], i
        while k >= 0:
            crumbs.append({"id": k, "name": tree.names[k] if k else "Mac"})
            k = tree.parents[k]
        return {
            "path": report.display(tree.path(i)),
            "bytes": tree.total[i],
            "crumbs": crumbs[::-1],
            "rows": sorted(rows, key=lambda r: -r["bytes"]),
        }

    def biggest(self, top=50):
        big = sorted(self.tree.big, key=lambda x: -x[2])[:top]
        return [self.item(d, n, bytes=s, dir=False) for d, n, s in big]

    def groups(self):
        groups = report.groups(self.tree, self.home)
        for g in groups:
            g["items"] = [
                self.item(x["id"], bytes=x["bytes"], dir=True)
                for x in g["items"]
                if x["bytes"]
            ]
        return groups

    def suggestions(self):
        with self.finding:
            tree = self.tree
            if self.found[0] is not tree:
                earlier = report.list_snapshots(self.data_dir)[
                    1:
                ]  # the newest one is this scan
                snapshot = (
                    report.load_snapshot(self.data_dir, earlier[0]) if earlier else None
                )
                tmp = self.bin.guard.tmp
                self.found = (
                    tree,
                    suggest.suggestions(
                        tree,
                        self.home,
                        tmp,
                        self.bin.guard,
                        self.bin._open(),
                        snapshot=snapshot,
                        minimum=self.suggest_minimum,
                    ),
                )
            return suggest.current(self.found[1], tree)

    def preview(self, items):
        plan = self.bin.preview(self.tree, items)
        tree, found = self.found
        if (
            tree is self.tree
        ):  # say what the suggestion said, not the general group text
            says = {
                x["path"]: f"{row['name']}. {row['effect']}"
                for level in ("safe", "check")
                for row in found[level]["rows"]
                for x in row["items"]
            }
            for row in plan["items"]:
                row["what"] = says.get(row["path"], row["what"])
        return plan

    def changes(self, since):
        rows = report.diff(self.tree, report.load_snapshot(self.data_dir, since))
        for r in rows:
            i = self.tree.find(r["path"])
            r.update(id=i, file=None, dir=True, path=report.display(r["path"]))
            r["lock"] = self.bin.guard.reason(r["path"])
        return rows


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
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'",
        )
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
                app.tree.item_path({"id": i})
                return self.send(200, app.rows(i))
            if url.path == "/api/groups":
                return self.send(200, {"groups": app.groups()})
            if url.path == "/api/suggestions":
                return self.send(200, app.suggestions())
            if url.path == "/api/biggest":
                return self.send(200, {"files": app.biggest()})
            if url.path == "/api/diff":
                return self.send(200, {"rows": app.changes(query["since"])})
        except (KeyError, ValueError, OSError):
            return self.send(400, {"error": "bad request"})
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        app = self.server.app
        path = urlsplit(self.path).path
        port = self.server.server_address[1]
        local = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
        if not self.allowed(path) or self.headers.get("Origin") not in local:
            return self.send(403, {"error": "forbidden"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 1_000_000:
                raise ValueError("too large")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("bad request")  # noqa: TRY004 - answered as 400
            if path == "/api/scan":
                app.start_scan()
                return self.send(200, {})
            if path == "/api/open-trash":
                app.open_trash()
                return self.send(200, {})
            if path in ("/api/reveal", "/api/preview", "/api/trash"):
                if not app.tree or app.state["state"] == "scanning":
                    raise ValueError("wait for the scan to finish")
                if path == "/api/reveal":
                    app.reveal(app.tree.item_path(body))
                    return self.send(200, {})
                if path == "/api/preview":
                    return self.send(200, app.preview(body.get("items")))
                return self.send(200, app.bin.move(app.tree, body.get("confirm")))
        except (ValueError, OSError) as e:
            return self.send(400, {"error": str(e)})
        return self.send(404, {"error": "not found"})


def make_server(app, port=0):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.app = app
    return httpd
