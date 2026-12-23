# server.py — ThreadingHTTPServer: layani frontend statis + dispatch /api/* + upgrade WS
import json
import mimetypes
import os
import socketserver
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

from . import config
from .api import Api, ApiError
from . import ws as wsmod


class RaalayServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, api):
        self.api = api
        super().__init__(addr, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "RaaLay/" + config.CONSTANTS["version"]
    protocol_version = "HTTP/1.1"
    query = None
    _ws_handshake = False

    def log_message(self, fmt, *args):
        # Redact query (bisa berisi token) — kontrak §5.9: token nggak boleh masuk log
        reqline = args[0] if args else ""
        parts = reqline.split(" ")
        if len(parts) >= 2:
            parts[1] = parts[1].split("?")[0]
            sys.stderr.write("[raalay] %s %s %s\n" % (parts[0], parts[1], args[1] if len(args) > 1 else ""))
        else:
            sys.stderr.write("[raalay] %s\n" % reqline)

    # ---- CORS helper (kontrak §5.7) ----
    def send_cors(self):
        c = config.CONSTANTS["cors"]
        self.send_header("Access-Control-Allow-Origin", c["allow_origin"])
        self.send_header("Access-Control-Allow-Methods", c["allow_methods"])
        self.send_header("Access-Control-Allow-Headers", c["allow_headers"])
        self.send_header("Access-Control-Max-Age", str(c["max_age"]))

    def reply_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def reply_empty(self, status=204):
        self.send_response(status)
        self.send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def reply_error(self, err):
        """Err standar kontrak §1.4. Pesan internal nggak bocor ke guest."""
        self.reply_json(err.status, {"error": {"code": err.code, "message": err.message}})

    # ---- methods ----
    def do_OPTIONS(self):
        self.reply_empty(204)

    def _parse(self):
        parsed = urlparse(self.path)
        self.query = parse_qs(parsed.query, keep_blank_values=True)
        return parsed

    def do_GET(self):
        parsed = self._parse()
        if parsed.path == "/ws":
            self._upgrade_ws()
            return
        if parsed.path.startswith("/api/"):
            self._dispatch(parsed, "GET")
            return
        self._serve_static(parsed.path)

    def do_POST(self):
        parsed = self._parse()
        if parsed.path.startswith("/api/"):
            self._dispatch(parsed, "POST")

    def do_PUT(self):
        parsed = self._parse()
        if parsed.path.startswith("/api/"):
            self._dispatch(parsed, "PUT")

    def do_DELETE(self):
        parsed = self._parse()
        if parsed.path.startswith("/api/"):
            self._dispatch(parsed, "DELETE")

    def _dispatch(self, parsed, method):
        try:
            handled = self.server.api.dispatch(self, parsed.path, method)
        except ApiError as e:
            self.reply_error(e)
        except BrokenPipeError:
            raise
        except Exception as e:  # noqa: BLE001 — sesuatu tak terduga
            sys.stderr.write("[raalay] internal: %r\n" % (e,))
            self.reply_error(ApiError(500, "INTERNAL", "Error server nggak terduga"))

    # ---- WebSocket upgrade (kontrak §4) ----
    def _upgrade_ws(self):
        key = self.headers.get("Sec-WebSocket-Key")
        upgrade = (self.headers.get("Upgrade") or "").lower()
        if not key or upgrade != "websocket":
            self.reply_error(ApiError(400, "INVALID_BODY", "Bukan handshake WebSocket"))
            return
        token = (self.query.get("token") or [None])[0]
        sess = self.server.api.auth.validate(token)
        if not sess:
            # token invalid -> 401 sebelum upgrade; kontrak §4.3 (code 4401
            # dipakai kalau udah upgrade, jadi kita tolak di sini)
            self.reply_error(ApiError(401, "AUTH_REQUIRED", "Token hilang atau kadaluarsa"))
            return
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", wsmod.accept_key(key))
        self.end_headers()
        self.close_connection = False

        conn = wsmod.Connection(self.connection, self.rfile, self.server.api.hub)
        self.server.api.hub.register(conn)

        def on_message(obj):
            action = obj.get("action")
            if action == "ping":
                conn.send_text(json.dumps({"event": "pong"}))
            # subscribe/ lain: diabaikan (server broadcast semua)

        conn.serve_forever(on_message)

    # ---- static frontend ----
    def _serve_static(self, path):
        frontend = self.server.api.frontend_dir
        rel = unquote(path.lstrip("/"))
        if not rel or rel.endswith("/"):
            rel += "index.html"
        full = os.path.normpath(os.path.join(frontend, rel))
        # path safety buat file statis juga (realpath prefix check)
        real = os.path.realpath(full)
        root_real = os.path.realpath(frontend)
        if real != root_real and not real.startswith(root_real + os.sep):
            self.reply_error(ApiError(403, "FORBIDDEN", "Di luar frontend"))
            return
        if not os.path.isfile(real):
            # query (?qr=, ?host_token=) tetap dilayani index.html
            real = os.path.join(frontend, "index.html")
            if not os.path.isfile(real):
                self.reply_error(ApiError(404, "NOT_FOUND", "Frontend nggak ada"))
                return
        ctype = mimetypes.guess_type(real)[0]
        if real.endswith(".js"):
            ctype = "application/javascript"
        try:
            with open(real, "rb") as f:
                body = f.read()
        except OSError:
            self.reply_error(ApiError(500, "INTERNAL", "Gagal baca file statis"))
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def find_free_port(preferred):
    """Preferred kepakai -> cari kosong berikutnya di port range constants (kontrak §1.1)."""
    c = config.CONSTANTS
    lo, hi = c["port_range_min"], c["port_range_max"]
    candidates = [preferred] + [p for p in range(lo, hi + 1) if p != preferred]
    return candidates
