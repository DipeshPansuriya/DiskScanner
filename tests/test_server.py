import http.client
import json
import os
import tempfile
import threading
import time
import unittest

from diskscanner import scan, server, trash


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.tmp.name)
        os.makedirs(f"{root}/vol/a")
        with open(f"{root}/vol/a/f", "wb") as f:
            f.write(os.urandom(100_000))
        cls.opened = []
        cls.app = server.App(
            f"{root}/vol",
            f"{root}/data",
            home=f"{root}/vol",
            workers=1,
            reveal=cls.opened.append,
            open_trash=lambda: cls.opened.append("TRASH"),
            bin=trash.Bin(
                trash.Guard(
                    f"{root}/vol", hubs=[], own=f"{root}/data", tmp=f"{root}/T"
                ),
                f"{root}/data",
                open_files=list,
                mover=lambda p: os.rename(p, f"{root}/gone"),
            ),
        )
        cls.httpd = server.make_server(cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, token=True, host=None, body=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin and method == "POST":
            headers["Origin"] = (
                origin if isinstance(origin, str) else f"http://127.0.0.1:{self.port}"
            )
        if token:
            headers["X-Token"] = self.app.token
        c.request(
            method, path, body=json.dumps(body) if body else None, headers=headers
        )
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_binds_loopback_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_foreign_host_rejected(self):
        for path in ("/", "/api/status"):
            self.assertEqual(self.call("GET", path, host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/", host=f"localhost:{self.port}")[0], 200)

    def test_api_needs_token(self):
        self.assertEqual(self.call("GET", "/api/status", token=False)[0], 403)
        self.assertEqual(self.call("POST", "/api/scan", token=False)[0], 403)
        self.assertEqual(self.call("GET", "/", token=False)[0], 200)

    def test_scan_tree_and_reveal(self):
        self.assertEqual(self.call("POST", "/api/scan")[0], 200)
        for _ in range(100):
            status = json.loads(self.call("GET", "/api/status")[1])
            if status["state"] != "scanning":
                break
            time.sleep(0.05)
        self.assertEqual(status["state"], "done", status)
        tree = json.loads(self.call("GET", "/api/tree?id=0")[1])
        row = tree["rows"][0]
        self.assertEqual(row["name"], "a")
        self.assertEqual(self.call("GET", "/api/groups")[0], 200)
        self.assertEqual(self.call("GET", "/api/snapshots")[0], 200)
        self.assertEqual(
            self.call("POST", "/api/reveal", body={"id": row["id"]})[0], 200
        )
        self.assertTrue(self.opened[-1].endswith("/vol/a"))
        self.assertEqual(self.call("POST", "/api/reveal", body={"id": 10**9})[0], 400)

    def test_post_needs_local_origin(self):
        for origin in (False, "http://evil.example", "null"):
            for path in (
                "/api/scan",
                "/api/preview",
                "/api/trash",
                "/api/reveal",
                "/api/open-trash",
            ):
                self.assertEqual(
                    self.call("POST", path, origin=origin)[0], 403, (origin, path)
                )

    def test_trash_flow(self):
        root = self.app.root
        os.makedirs(f"{root}/b/c", exist_ok=True)
        old = time.time() - 3600
        for p in (f"{root}/b/c", f"{root}/b"):
            os.utime(p, (old, old))
        self.app.tree = scan.scan(root)
        item = {"id": self.app.tree.find(f"{root}/b/c")}
        for method, path in (("GET", "/api/preview"), ("GET", "/api/trash")):
            self.assertEqual(self.call(method, path)[0], 404)
        self.assertEqual(
            self.call("POST", "/api/preview", token=False, body={"items": [item]})[0],
            403,
        )
        self.assertEqual(
            self.call("POST", "/api/trash", body={"confirm": "made-up"})[0], 400
        )
        self.assertEqual(
            self.call("POST", "/api/preview", body={"items": [{"id": 99999}]})[0], 400
        )
        status, data = self.call("POST", "/api/preview", body={"items": [item]})
        self.assertEqual(status, 200)
        confirm = json.loads(data)["confirm"]
        status, data = self.call("POST", "/api/trash", body={"confirm": confirm})
        self.assertTrue(json.loads(data)["results"][0]["ok"], data)
        self.assertEqual(
            self.call("POST", "/api/trash", body={"confirm": confirm})[0], 400
        )
        self.assertEqual(self.call("POST", "/api/open-trash")[0], 200)
        self.assertEqual(self.opened[-1], "TRASH")

    def test_suggestions(self):
        root = self.app.root
        os.makedirs(f"{root}/.npm/_cacache", exist_ok=True)
        with open(f"{root}/.npm/_cacache/f", "wb") as f:
            f.write(os.urandom(100_000))
        self.app.tree = scan.scan(root)
        self.app.suggest_minimum = 50_000
        self.assertEqual(self.call("GET", "/api/suggestions", token=False)[0], 403)
        status, data = self.call("GET", "/api/suggestions")
        self.assertEqual(status, 200, data)
        row = json.loads(data)["safe"]["rows"][0]
        self.assertEqual(row["name"], "npm download cache")
        item = {"id": row["items"][0]["id"], "file": row["items"][0]["file"]}
        plan = json.loads(self.call("POST", "/api/preview", body={"items": [item]})[1])
        self.assertIn(row["effect"], plan["items"][0]["what"])


if __name__ == "__main__":
    unittest.main()
