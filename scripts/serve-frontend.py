#!/usr/bin/env python3
"""serve-frontend.py — serve folder frontend/ doang (tanpa API), buat
nyoba-nyoba UI statis/CSS tanpa backend. Endpoint /api/* bakal 404 — UI tetap
nampilin "Nggak bisa reach server" sesuai docs ideas §6.3.

Usage: python3 scripts/serve-frontend.py [port]   (default 8099)
"""
import http.server
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.abspath(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("Frontend statis: http://127.0.0.1:%d/ (tanpa API)" % port)
    server.serve_forever()
