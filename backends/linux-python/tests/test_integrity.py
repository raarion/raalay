"""Regresi integritas data backend Linux. Stdlib saja; server dijalankan in-process."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from raalay import ws  # noqa: E402
from raalay.api import Api  # noqa: E402
from raalay.server import Handler, RaalayServer  # noqa: E402


class IntegrityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Handler.log_message = lambda *a: None
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        api = Api(root=cls.root, frontend_dir=cls.root, password="pw")
        api.hub = ws.WsHub()
        cls.server = RaalayServer(("127.0.0.1", 0), api)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.token, _ = api.auth.issue("host", "host")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def request(self, method, path, body=None, ctype=None):
        headers = {"Authorization": "Bearer " + self.token}
        if ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def upload(self, name, data, overwrite="false"):
        body = (
            '--X\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\n%s\r\n'
            '--X\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n\r\n'
            % (overwrite, name)
        ).encode("utf-8") + data + b"\r\n--X--\r\n"
        return self.request("POST", "/api/files/upload", body, "multipart/form-data; boundary=X")[0]

    def download(self, name):
        return self.request("GET", "/api/files/download?path=" + urllib.parse.quote(name))

    def read(self, name):
        with open(os.path.join(self.root, name), "rb") as f:
            return f.read()

    def parallel(self, jobs):
        results = [None] * len(jobs)

        def run(i):
            results[i] = self.upload(*jobs[i])

        threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def test_parallel_uploads_stay_intact(self):
        jobs = [("p%d.bin" % i, bytes([65 + i]) * 5000000) for i in range(6)]
        self.assertEqual(self.parallel(jobs), [201] * 6)
        for name, data in jobs:
            self.assertTrue(self.read(name) == data, name + " rusak")

    def test_same_name_without_overwrite_has_one_winner(self):
        results = self.parallel([("sama.bin", bytes([65 + i]) * 100000) for i in range(6)])
        self.assertEqual(sorted(results), [201] + [409] * 5)

    def test_non_ascii_name_roundtrip(self):
        for name in ("laporan-é.txt", "catatan 📷.txt"):
            self.assertEqual(self.upload(name, b"isi"), 201)
            self.assertIn(name, os.listdir(self.root))
            status, headers, body = self.download(name)
            self.assertEqual((status, body), (200, b"isi"))
            self.assertIn("filename*=UTF-8''" + urllib.parse.quote(name, safe=""),
                          headers["Content-Disposition"])

    def test_svg_is_sandboxed(self):
        self.assertEqual(self.upload("x.svg", b"<svg/>"), 201)
        _, headers, _ = self.download("x.svg")
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_text_save_keeps_mode_and_leaves_no_tmp(self):
        self.assertEqual(self.upload("e.txt", b"lama"), 201)
        path = os.path.join(self.root, "e.txt")
        os.chmod(path, 0o640)
        body = json.dumps({"path": "e.txt", "content": "baru"}).encode("utf-8")
        self.assertEqual(self.request("PUT", "/api/files/content", body, "application/json")[0], 200)
        self.assertEqual(self.read("e.txt"), b"baru")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)
        self.assertFalse([n for n in os.listdir(self.root) if n.endswith(".tmp")])


if __name__ == "__main__":
    unittest.main()
