"""Endpoint khusus host: password dan henti server."""
import json
import threading
import unittest

from test_integrity import IntegrityTest as Base  # setup server in-process


class HostTest(Base):
    def guest(self, method, path):
        host, self.token = self.token, self.server.api.auth.issue("guest", "g")[0]
        try:
            return self.request(method, path)[0]
        finally:
            self.token = host

    def test_access_and_stop(self):
        stopped = threading.Event()
        self.server.api.stop_hook = stopped.set
        self.assertEqual(self.guest("GET", "/api/host/access"), 403)
        self.assertEqual(self.guest("POST", "/api/host/stop"), 403)
        status, _, body = self.request("GET", "/api/host/access")
        self.assertEqual((status, json.loads(body)["password"]), (200, "pw"))
        self.assertFalse(stopped.is_set())
        self.assertEqual(self.request("POST", "/api/host/stop")[0], 204)
        self.assertTrue(stopped.wait(3))


# jangan jalankan ulang tes integritas lewat warisan
for _name in [n for n in dir(Base) if n.startswith("test_")]:
    setattr(HostTest, _name, None)
del Base

if __name__ == "__main__":
    unittest.main()
