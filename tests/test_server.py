import http.client
import json
import os
import tempfile
import threading
import time
import unittest

from diskscanner import server


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.tmp.name)
        os.makedirs(f"{root}/vol/a")
        with open(f"{root}/vol/a/f", "wb") as f:
            f.write(os.urandom(100_000))
        cls.opened = []
        cls.app = server.App(f"{root}/vol", f"{root}/data", home=f"{root}/vol",
                             workers=1, reveal=cls.opened.append)
        cls.httpd = server.make_server(cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, token=True, host=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            headers["X-Token"] = self.app.token
        c.request(method, path, body=json.dumps(body) if body else None, headers=headers)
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
        self.assertEqual(self.call("POST", "/api/reveal", body={"id": row["id"]})[0], 200)
        self.assertTrue(self.opened[-1].endswith("/vol/a"))
        self.assertEqual(self.call("POST", "/api/reveal", body={"id": 10**9})[0], 400)


if __name__ == "__main__":
    unittest.main()
