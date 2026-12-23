#!/usr/bin/env python3
"""RaaLay dev mock server — kontrak penuh (api-contract.md) dgn data dummy in-memory.

Standar library saja, standalone (nggak import dari backends/) biar bisa jalan
dari checkout manapun. Frontend dilayani dari repo frontend/ di "/".

Usage: python3 scripts/dev-mock-server.py [--port 8080] [--no-browser]
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import secrets
import socket
import struct
import sys
import threading
import time
from collections import deque
from email.parser import BytesParser
from email.policy import default as email_policy_default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(REPO_ROOT, "frontend")
with open(os.path.join(REPO_ROOT, "shared", "constants.json"), "r", encoding="utf-8") as f:
    CONSTANTS = json.load(f)

START_TIME = time.time()

# ---------------------------------------------------------------- dummy FS ---
# {relpath: {"type": "file"|"dir", "content": bytes, "mtime": float}}
MOCK_FS = {}
MOCK_FS_LOCK = threading.Lock()


def _seed_dummy_data():
    now = time.time()
    docs = {
        "notes.txt": "Halo dunia\nIni file dummy RaaLay.\nBaris ketiga.\n",
        "config.json": json.dumps({"app": "RaaLay", "dummy": True, "items": [1, 2, 3]}, indent=2),
        "subdir": None,
        "subdir/readme.md": "# Subfolder\n\nIsi markdown dummy buat tes edit teks.\n",
        "logs": None,
        "logs/app.log": "2026-01-01 INFO start\n2026-01-01 INFO dummy log line\n",
        "catatan panjang.txt": "Tes nama file dengan spasi.\n" * 5,
    }
    with MOCK_FS_LOCK:
        for rel, content in docs.items():
            if content is None:
                MOCK_FS[rel] = {"type": "dir", "content": b"", "mtime": now}
            else:
                MOCK_FS[rel] = {"type": "file", "content": content.encode("utf-8"), "mtime": now}


_seed_dummy_data()

# ------------------------------------------------------------------- auth ----
TOKENS = {}          # token -> {role, username, expires_at}
QR_CODES = {}        # code -> {expires_at, used}
LOGIN_ATTEMPTS = {}  # ip -> deque[timestamps]
LOCK = threading.Lock()


def _new_token(role, username):
    ttl = CONSTANTS["host_token_ttl_seconds"] if role == "host" else CONSTANTS["token_ttl_seconds"]
    token = secrets.token_urlsafe(32)  # >=32 byte entropy, URL-safe
    with LOCK:
        TOKENS[token] = {
            "role": role,
            "username": username,
            "expires_at": int(time.time()) + ttl,
        }
    return token, int(time.time()) + ttl


def _token_from_request(parts):
    auth = parts.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    qs = parts._query
    if "token" in qs:
        return qs["token"][0]
    return None


def _session(parts):
    tok = _token_from_request(parts)
    if not tok:
        return None
    with LOCK:
        sess = TOKENS.get(tok)
        if sess and sess["expires_at"] < time.time():
            del TOKENS[tok]
            return None
        return dict(sess) if sess else None


def _rate_limited(ip):
    """5 percobaan GAGAL / 60 detik / IP (kontrak §2.3)."""
    window = CONSTANTS["login_rate_limit_window_seconds"]
    maxn = CONSTANTS["login_rate_limit_attempts"]
    now = time.time()
    with LOCK:
        dq = LOGIN_ATTEMPTS.setdefault(ip, deque())
        while dq and dq[0] < now - window:
            dq.popleft()
        return len(dq) >= maxn


def _record_failed_login(ip):
    with LOCK:
        LOGIN_ATTEMPTS.setdefault(ip, deque()).append(time.time())


def _new_qr_code(host_ip, port):
    # format RL-XXXXXX-YYYYYY (docs ideas D11); prefix dari constants
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    def rand6():
        return "".join(secrets.choice(alphabet) for _ in range(6))
    code = CONSTANTS["qr_code_prefix"] + rand6() + "-" + rand6()
    expires = int(time.time()) + CONSTANTS["qr_code_ttl_seconds"]
    with LOCK:
        QR_CODES[code] = {"expires_at": expires, "used": False}
    return code, expires, "http://%s:%d/?qr=%s" % (host_ip, port, code)


# ------------------------------------------------------------------- paths ---
# Validasi path kontrak §3.1. Mock FS nggak punya filesystem asli, tapi aturan
# tetap ditegakkan persis (test path traversal wajib lulus).
def validate_relpath(raw):
    if raw is None:
        return None, "path hilang"
    p = raw.replace("\\", "/")
    if p.startswith("/"):
        return None, "leading slash"
    if "\x00" in p or any(ord(c) < 32 for c in p):
        return None, "karakter kontrol"
    segs = [s for s in p.split("/") if s != ""]
    if any(s == "." for s in segs):
        segs = [s for s in segs if s != "."]
    if any(s == ".." for s in segs):
        return None, "segmen .."
    if any(len(s.encode("utf-8")) > 255 for s in segs):
        return None, "segmen > 255 byte"
    return "/".join(segs), None


def validate_name(raw):
    """Nama file upload: nolak /, \\, .., karakter kontrol (docs ideas §5.1)."""
    if not raw:
        return None
    if "\\" in raw or "/" in raw or raw == ".." or raw == ".":
        return None
    if "\x00" in raw or any(ord(c) < 32 for c in raw):
        return None
    if len(raw.encode("utf-8")) > 255:
        return None
    return raw


def fs_get(rel):
    if rel == "":
        return {"type": "dir", "content": b"", "mtime": START_TIME}  # root selalu dir
    with MOCK_FS_LOCK:
        node = MOCK_FS.get(rel)
        return dict(node) if node else None


def fs_list(rel):
    prefix = rel + "/" if rel else ""
    out = []
    with MOCK_FS_LOCK:
        for path in MOCK_FS:
            if path == rel:
                continue
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):]
            if "/" in rest:
                # direktori implisit, cuma level pertama
                child = rest.split("/", 1)[0]
                child_path = prefix + child
                if child_path not in [e["path"] for e in out]:
                    out.append({"path": child_path, "type": "directory"})
            else:
                out.append({"path": path, "type": "file"})
    return out


def fs_write(rel, content):
    now = time.time()
    with MOCK_FS_LOCK:
        # bikin direktori induk implisit
        parts = rel.split("/")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            if parent not in MOCK_FS:
                MOCK_FS[parent] = {"type": "dir", "content": b"", "mtime": now}
        MOCK_FS[rel] = {"type": "file", "content": content, "mtime": now}


def fs_delete(rel, recursive):
    if rel not in MOCK_FS:
        return False, "NOT_FOUND"
    node = MOCK_FS[rel]
    if node["type"] == "dir":
        children = fs_list(rel)
        if children and not recursive:
            return False, "CONFLICT"
        prefix = rel + "/"
        with MOCK_FS_LOCK:
            for path in list(MOCK_FS):
                if path == rel or path.startswith(prefix):
                    del MOCK_FS[path]
        return True, None
    with MOCK_FS_LOCK:
        del MOCK_FS[rel]
    return True, None


# ------------------------------------------------------------------- kinds ---
EXT_KIND = {
    "txt": "text", "md": "text", "json": "text", "csv": "text", "log": "text",
    "xml": "text", "yml": "text", "yaml": "text", "js": "text", "css": "text",
    "py": "text", "html": "text", "ini": "text", "conf": "text", "sh": "text",
    "png": "image", "jpg": "image", "jpeg": "image", "gif": "image",
    "webp": "image", "bmp": "image", "svg": "image",
    "mp4": "video", "webm": "video", "mkv": "video", "mov": "video", "avi": "video",
    "mp3": "audio", "wav": "audio", "ogg": "audio", "flac": "audio", "m4a": "audio",
    "pdf": "pdf",
    "zip": "archive", "tar": "archive", "gz": "archive", "tgz": "archive",
    "rar": "archive", "7z": "archive",
}


def file_kind(name):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return EXT_KIND.get(ext, "other")


def mime_for(name, kind):
    m, _ = mimetypes.guess_type(name)
    if m:
        return m
    return {
        "text": "text/plain; charset=utf-8",
        "image": "application/octet-stream",
        "pdf": "application/pdf",
    }.get(kind, "application/octet-stream")


def entry_payload(rel, node):
    name = rel.rsplit("/", 1)[-1]
    if node["type"] == "dir":
        return {
            "name": name, "path": rel, "type": "directory",
            "size": None, "modified_at": int(node["mtime"]),
            "readable": True, "writable": True,
        }
    return {
        "name": name, "path": rel, "type": "file",
        "kind": file_kind(name), "size": len(node["content"]),
        "modified_at": int(node["mtime"]),
        "readable": True, "writable": True,
    }


def capabilities(platform):
    caps = {
        "upload": True, "download": True, "edit_text": True,
        "preview_text": True, "preview_image": True, "preview_video": True,
        "preview_audio": True, "preview_pdf": True,
        "mkdir": True, "rename": True, "delete": True,
        "qr_pairing": True, "websocket": True,
        "max_upload_bytes": CONSTANTS["max_upload_bytes"],
    }
    if platform == "android":
        caps["preview_pdf"] = False  # kontrak §1.6: false di Android 7
    return caps


# ------------------------------------------------------------- WS helpers ----
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_CLIENTS = []  # socket aktif (dgn lock) buat broadcast file.changed
WS_CLIENTS_LOCK = threading.Lock()


def ws_broadcast(event, data):
    msg = json.dumps({"event": event, "data": data}).encode("utf-8")
    with WS_CLIENTS_LOCK:
        dead = []
        for sock in WS_CLIENTS:
            try:
                ws_send_text(sock, msg.decode("utf-8"))
            except OSError:
                dead.append(sock)
        for sock in dead:
            WS_CLIENTS.remove(sock)


def ws_accept(key):
    digest = hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_send_text(sock, text):
    payload = text.encode("utf-8")
    header = bytearray([0x81])  # FIN + opcode text
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack(">H", n))
    else:
        header.append(127)
        header.extend(struct.pack(">Q", n))
    sock.sendall(bytes(header) + payload)


def ws_close(sock, code):
    payload = struct.pack(">H", code)
    header = bytes([0x88, len(payload)])
    try:
        sock.sendall(header + payload)
    except OSError:
        pass


def ws_read_frame(rfile):
    """Baca 1 frame client (masked). Return (opcode, payload) atau None."""
    hdr = rfile.read(2)
    if not hdr or len(hdr) < 2:
        return None
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack(">H", rfile.read(2))[0]
    elif length == 127:
        length = struct.unpack(">Q", rfile.read(8))[0]
    mask = rfile.read(4) if masked else b"\x00\x00\x00\x00"
    data = rfile.read(length) if length else b""
    if masked and data:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return opcode, data


class MockHandler(BaseHTTPRequestHandler):
    server_version = "RaaLayMock/1.0"
    protocol_version = "HTTP/1.1"
    _query = None

    def log_message(self, fmt, *args):
        # Redact query (bisa berisi token) — kontrak §5.9
        reqline = args[0] if args else ""
        parts = reqline.split(" ")
        if len(parts) >= 2:
            parts[1] = parts[1].split("?")[0]
            sys.stderr.write("[mock] %s %s %s\n" % (parts[0], parts[1], args[1] if len(args) > 1 else ""))
        else:
            sys.stderr.write("[mock] %s\n" % reqline)

    # ---- infrastruktur response ----
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", CONSTANTS["cors"]["allow_origin"])
        self.send_header("Access-Control-Allow-Methods", CONSTANTS["cors"]["allow_methods"])
        self.send_header("Access-Control-Allow-Headers", CONSTANTS["cors"]["allow_headers"])
        self.send_header("Access-Control-Max-Age", str(CONSTANTS["cors"]["max_age"]))

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _err(self, status, code, message):
        self._json(status, {"error": {"code": code, "message": message}})

    def _empty(self, status=204):
        self.send_response(status)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _read_json(self):
        body = self._read_body()
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def do_OPTIONS(self):
        self._empty(204)

    # ---- routing ----
    def do_GET(self):
        parsed = urlparse(self.path)
        self._query = parse_qs(parsed.query, keep_blank_values=True)
        if parsed.path == "/ws":
            self._handle_ws()
            return
        if parsed.path.startswith("/api/"):
            self._route_api(parsed)
            return
        self._serve_static(parsed.path)

    def do_POST(self):
        parsed = urlparse(self.path)
        self._query = parse_qs(parsed.query, keep_blank_values=True)
        if parsed.path.startswith("/api/"):
            self._route_api(parsed)

    def do_PUT(self):
        self.do_POST()

    def do_DELETE(self):
        parsed = urlparse(self.path)
        self._query = parse_qs(parsed.query, keep_blank_values=True)
        if parsed.path.startswith("/api/"):
            self._route_api(parsed)

    def _route_api(self, parsed):
        path = parsed.path
        method = self.command
        remote_ip = self.client_address[0]

        if path == "/api/health" and method == "GET":
            self._json(200, {"ok": True, "uptime_seconds": int(time.time() - START_TIME)})
            return

        if path == "/api/info" and method == "GET":
            self._json(200, self._info_payload())
            return

        if path == "/api/auth/login" and method == "POST":
            if _rate_limited(remote_ip):
                self._err(429, "RATE_LIMITED", "Kebanyakan percobaan. Coba lagi semenit.")
                return
            data = self._read_json()
            if not isinstance(data, dict) or "password" not in data:
                self._err(400, "INVALID_BODY", "Field wajib hilang atau JSON rusak")
                return
            # Mock: terima kredensial apapun; username "host" -> role host
            username = (data.get("username") or "guest").strip() or "guest"
            role = "host" if username.lower() == "host" else "guest"
            if username.lower() == "wronguser":
                # jalur "gagal" buat tes rate limit (mock: kredensial diterima kecuali ini)
                _record_failed_login(remote_ip)
                self._err(401, "AUTH_FAILED", "Username atau password salah")
                return
            token, expires = _new_token(role, username)
            self._json(200, {"token": token, "expires_at": expires, "role": role})
            return

        if path == "/api/auth/qr" and method == "POST":
            data = self._read_json()
            if not isinstance(data, dict) or not data.get("qr_code"):
                self._err(400, "INVALID_BODY", "Field wajib hilang atau JSON rusak")
                return
            code = data["qr_code"]
            with LOCK:
                entry = QR_CODES.get(code)
                if not entry or entry["used"] or entry["expires_at"] < time.time():
                    self._err(401, "AUTH_FAILED", "Kode QR nggak dikenal, udah kepakai, atau kadaluarsa")
                    return
                entry["used"] = True
            token, expires = _new_token("guest", "guest")
            self._json(200, {"token": token, "expires_at": expires, "role": "guest"})
            return

        # ---- di bawah ini wajib token ----
        sess = _session(self)
        if not sess:
            self._err(401, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
            return

        if path == "/api/auth/qr/generate" and method == "GET":
            if sess["role"] != "host":
                self._err(403, "FORBIDDEN", "Cuma host yang boleh")
                return
            code, expires, url = _new_qr_code(self._host_ip(), self.server.server_port)
            self._json(200, {"qr_code": code, "qr_url": url, "expires_at": expires})
            return

        if path == "/api/auth/logout" and method == "POST":
            tok = _token_from_request(self)
            with LOCK:
                TOKENS.pop(tok, None)
            self._empty(204)
            return

        if path == "/api/auth/me" and method == "GET":
            self._json(200, {
                "role": sess["role"],
                "username": sess["username"],
                "expires_at": sess["expires_at"],
            })
            return

        if path == "/api/files" and method == "GET":
            self._api_list()
            return
        if path == "/api/files/download" and method == "GET":
            self._api_download()
            return
        if path == "/api/files/content" and method == "GET":
            self._api_get_content()
            return
        if path == "/api/files/content" and method == "PUT":
            self._api_put_content()
            return
        if path == "/api/files/upload" and method == "POST":
            self._api_upload()
            return
        if path == "/api/files" and method == "DELETE":
            self._api_delete()
            return
        if path == "/api/files/mkdir" and method == "POST":
            self._api_mkdir()
            return
        if path == "/api/files/rename" and method == "POST":
            self._api_rename()
            return
        if path == "/api/files/stat" and method == "GET":
            self._api_stat()
            return

        self._err(404, "NOT_FOUND", "Endpoint nggak ada")

    # ---- endpoint body ----
    def _host_ip(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            return "127.0.0.1"

    def _info_payload(self):
        port = self.server.server_port
        return {
            "app": CONSTANTS["app"],
            "version": CONSTANTS["version"],
            "contract_version": CONSTANTS["contract_version"],
            "platform": "linux",
            "host_name": "MOCK-HOST",
            "host_ip": self._host_ip(),
            "port": port,
            "requires_auth": True,
            "auth_methods": CONSTANTS["auth_methods"],
            "capabilities": capabilities("linux"),
            "transfer_dir_display": "~/" + CONSTANTS["transfer_dir_name"],
        }

    def _api_list(self):
        raw = self._query.get("path", [""])[0]
        rel, err = validate_relpath(unquote(raw))
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid: %s" % err)
            return
        include_hidden = self._query.get("include_hidden", ["false"])[0].lower() in ("1", "true")
        node = fs_get(rel)
        if not node or node["type"] != "dir":
            self._err(404, "NOT_FOUND", "Direktori nggak ada")
            return
        entries = []
        for child in fs_list(rel):
            child_node = fs_get(child["path"])
            if not child_node:
                continue
            name = child["path"].rsplit("/", 1)[-1]
            if name.startswith(".") and not include_hidden:
                continue  # dotfile hidden default (kontrak §3.1)
            entries.append(entry_payload(child["path"], child_node))
        self._json(200, {"path": rel, "entries": entries})

    def _api_download(self):
        raw = self._query.get("path", [""])[0]
        rel, err = validate_relpath(unquote(raw))
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        node = fs_get(rel)
        if not node or node["type"] != "file":
            self._err(404, "NOT_FOUND", "File nggak ada")
            return
        name = rel.rsplit("/", 1)[-1]
        data = node["content"]
        total = len(data)
        inline = self._query.get("inline", ["false"])[0].lower() in ("1", "true")

        rng = self.headers.get("Range")
        start, end = 0, total - 1
        partial = False
        if rng and rng.startswith("bytes="):
            spec = rng[6:].split(",")[0].strip()
            try:
                if spec.startswith("-"):
                    n = int(spec[1:])
                    start = max(0, total - n)
                    end = total - 1
                elif spec.endswith("-"):
                    start = int(spec[:-1])
                    end = total - 1
                else:
                    a, b = spec.split("-", 1)
                    start = int(a)
                    end = min(int(b), total - 1)
                if start > end or start >= total:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % total)
                    self._cors()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                partial = True
            except ValueError:
                self._err(416, "INTERNAL", "Range header ngaco")
                return

        body = data[start:end + 1]
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", mime_for(name, file_kind(name)))
        self._cors()
        self.send_header("Accept-Ranges", "bytes")  # wajib buat seek (kontrak §3.3)
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
        disp = "inline" if inline else "attachment"
        safe_name = name.replace('"', "'")
        self.send_header("Content-Disposition", '%s; filename="%s"' % (disp, safe_name))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api_get_content(self):
        raw = self._query.get("path", [""])[0]
        rel, err = validate_relpath(unquote(raw))
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        node = fs_get(rel)
        if not node or node["type"] != "file":
            self._err(404, "NOT_FOUND", "File nggak ada")
            return
        if len(node["content"]) > CONSTANTS["max_text_edit_bytes"]:
            self._err(413, "TOO_LARGE", "File > 2 MiB, edit teks nggak didukung")
            return
        try:
            text = node["content"].decode("utf-8")  # strict (kontrak §3.5)
        except UnicodeDecodeError:
            self._err(400, "INVALID_BODY", "File bukan teks UTF-8 yang valid")
            return
        self._json(200, {
            "path": rel, "content": text, "encoding": "utf-8",
            "size": len(node["content"]), "modified_at": int(node["mtime"]),
        })

    def _api_put_content(self):
        data = self._read_json()
        if not isinstance(data, dict) or "path" not in data or "content" not in data:
            self._err(400, "INVALID_BODY", "Field wajib hilang atau JSON rusak")
            return
        rel, err = validate_relpath(data["path"])
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        node = fs_get(rel)
        if not node or node["type"] != "file":
            self._err(404, "NOT_FOUND", "File harus udah ada; bikin baru lewat upload")
            return
        content = data["content"]
        if not isinstance(content, str):
            self._err(400, "INVALID_BODY", "content harus string")
            return
        encoded = content.encode("utf-8")
        if len(encoded) > CONSTANTS["max_text_edit_bytes"]:
            self._err(413, "TOO_LARGE", "Konten > 2 MiB")
            return
        ims = data.get("if_modified_since")
        if ims is not None and int(ims) != int(node["mtime"]):
            self._err(409, "CONFLICT", "File berubah sejak terakhir dibaca")
            return
        fs_write(rel, encoded)
        node = fs_get(rel)
        ws_broadcast("file.changed", {"path": rel, "action": "modified"})
        self._json(200, {"path": rel, "size": len(encoded), "modified_at": int(node["mtime"])})

    def _api_upload(self):
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("multipart/form-data"):
            self._err(400, "INVALID_BODY", "Wajib multipart/form-data")
            return
        body = self._read_body()
        if len(body) > CONSTANTS["max_upload_bytes"] + (1 << 20):
            self._err(413, "TOO_LARGE", "Kelebihan max_upload_bytes")
            return
        try:
            wrapper = b"Content-Type: " + ctype.encode("ascii") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
            msg = BytesParser(policy=email_policy_default).parsebytes(wrapper)
        except Exception:
            self._err(400, "INVALID_BODY", "Multipart rusak")
            return

        file_part = None
        file_name = None
        target_dir = ""
        override_name = None
        overwrite = False
        for part in msg.iter_parts():
            field = part.get_param("name", header="content-disposition")
            if field == "file":
                file_part = part.get_payload(decode=True) or b""
                file_name = part.get_filename() or "file"
            elif field == "path":
                target_dir = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            elif field == "name":
                override_name = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            elif field == "overwrite":
                overwrite = (part.get_payload(decode=True) or b"").decode("utf-8", "replace").lower() in ("1", "true")

        if file_part is None:
            self._err(400, "INVALID_BODY", "Part file wajib ada")
            return
        if len(file_part) > CONSTANTS["max_upload_bytes"]:
            self._err(413, "TOO_LARGE", "Kelebihan max_upload_bytes")
            return

        target_dir, err = validate_relpath(target_dir or "")
        if err:
            self._err(400, "INVALID_PATH", "Path target nggak valid")
            return
        name = validate_name(override_name or file_name or "")
        if not name:
            self._err(400, "INVALID_PATH", "Nama file nggak valid")
            return
        rel = (target_dir + "/" + name) if target_dir else name

        existing = fs_get(rel)
        if existing and not overwrite:
            self._err(409, "CONFLICT", "Target udah ada")
            return
        fs_write(rel, file_part)
        node = fs_get(rel)
        ws_broadcast("file.changed", {"path": rel, "action": "created" if not existing else "modified"})
        self._json(201, {
            "path": rel, "name": name, "size": len(file_part),
            "modified_at": int(node["mtime"]),
        })

    def _api_delete(self):
        raw = self._query.get("path", [""])[0]
        rel, err = validate_relpath(unquote(raw))
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        if rel == "":
            self._err(400, "INVALID_PATH", "Nggak boleh hapus transfer root")
            return
        recursive = self._query.get("recursive", ["false"])[0].lower() in ("1", "true")
        node = fs_get(rel)
        if not node:
            self._err(404, "NOT_FOUND", "Nggak ada")
            return
        if node["type"] == "dir" and not recursive:
            children = fs_list(rel)
            if children:
                self._err(409, "CONFLICT", "Direktori nggak kosong")
            else:
                self._err(400, "INVALID_BODY", "Hapus direktori wajib recursive=true")
            return
        ok, err2 = fs_delete(rel, recursive)
        if not ok:
            self._err(404 if err2 == "NOT_FOUND" else 409, err2, "Gagal hapus")
            return
        ws_broadcast("file.changed", {"path": rel, "action": "deleted"})
        self._empty(204)

    def _api_mkdir(self):
        data = self._read_json()
        if not isinstance(data, dict) or not data.get("path"):
            self._err(400, "INVALID_BODY", "Field wajib hilang atau JSON rusak")
            return
        rel, err = validate_relpath(data["path"])
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        if fs_get(rel):
            self._err(409, "CONFLICT", "Udah ada")
            return
        now = time.time()
        with MOCK_FS_LOCK:
            parts = rel.split("/")
            for i in range(1, len(parts) + 1):
                parent = "/".join(parts[:i])
                if parent not in MOCK_FS:
                    MOCK_FS[parent] = {"type": "dir", "content": b"", "mtime": now}
        ws_broadcast("file.changed", {"path": rel, "action": "created"})
        self._json(201, {"path": rel, "created_at": int(now)})

    def _api_rename(self):
        data = self._read_json()
        if not isinstance(data, dict) or "from" not in data or "to" not in data:
            self._err(400, "INVALID_BODY", "Field wajib hilang atau JSON rusak")
            return
        src, err1 = validate_relpath(data["from"])
        dst, err2 = validate_relpath(data["to"])
        if err1 or err2 or not src or not dst:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        node = fs_get(src)
        if not node:
            self._err(404, "NOT_FOUND", "Sumber nggak ada")
            return
        if fs_get(dst):
            self._err(409, "CONFLICT", "Target udah ada")
            return
        now = time.time()
        with MOCK_FS_LOCK:
            prefix = src + "/"
            keys = [k for k in MOCK_FS if k == src or k.startswith(prefix)]
            if not keys:
                self._err(404, "NOT_FOUND", "Sumber nggak ada")
                return
            for k in keys:
                new_k = dst + k[len(src):]
                MOCK_FS[new_k] = MOCK_FS.pop(k)
                MOCK_FS[new_k]["mtime"] = now
        ws_broadcast("file.changed", {"path": dst, "action": "created"})
        self._json(200, {"from": src, "to": dst})

    def _api_stat(self):
        raw = self._query.get("path", [""])[0]
        rel, err = validate_relpath(unquote(raw))
        if err:
            self._err(400, "INVALID_PATH", "Path nggak valid")
            return
        node = fs_get(rel)
        if not node:
            self._err(404, "NOT_FOUND", "Nggak ada")
            return
        self._json(200, entry_payload(rel, node))

    # ---- static frontend ----
    def _serve_static(self, path):
        rel = unquote(path.lstrip("/"))
        if not rel or rel.endswith("/"):
            rel += "index.html"
        full = os.path.normpath(os.path.join(FRONTEND_DIR, rel))
        if not full.startswith(FRONTEND_DIR + os.sep) and full != FRONTEND_DIR:
            self._err(403, "FORBIDDEN", "Di luar frontend")
            return
        if not os.path.isfile(full):
            # SPA-ish: query (?qr=...) tetap ke index
            full = os.path.join(FRONTEND_DIR, "index.html")
            if not os.path.isfile(full):
                self._err(404, "NOT_FOUND", "Frontend nggak ada")
                return
        ctype, _ = mimetypes.guess_type(full)
        if full.endswith(".js"):
            ctype = "application/javascript"
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- WebSocket (kontrak §4) ----
    def _handle_ws(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self._err(400, "INVALID_BODY", "Bukan handshake WebSocket")
            return
        tok = self._query.get("token", [None])[0]
        with LOCK:
            sess = TOKENS.get(tok) if tok else None
            valid = bool(sess and sess["expires_at"] >= time.time())
        if not valid:
            # tutup dgn code 4401 sebelum upgrade (kontrak §4.3)
            self.send_response(401)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept(key))
        self.end_headers()
        self.connection.settimeout(600)
        with WS_CLIENTS_LOCK:
            WS_CLIENTS.append(self.connection)
        try:
            while True:
                frame = ws_read_frame(self.rfile)
                if frame is None:
                    return
                opcode, payload = frame
                if opcode == 0x8:  # close
                    ws_close(self.connection, 1000)
                    return
                if opcode == 0x9:  # ping -> pong
                    try:
                        self.connection.sendall(bytes([0x8A, len(payload)]) + payload)
                    except OSError:
                        return
                    continue
                if opcode == 0x1:  # text
                    try:
                        msg = json.loads(payload.decode("utf-8"))
                    except ValueError:
                        continue
                    action = msg.get("action")
                    if action == "ping":
                        ws_send_text(self.connection, json.dumps({"event": "pong"}))
                    # action lain: diabaikan (subscribe implisit semua)
        except (OSError, ValueError):
            return
        finally:
            with WS_CLIENTS_LOCK:
                if self.connection in WS_CLIENTS:
                    WS_CLIENTS.remove(self.connection)


def find_free_port(preferred):
    """Kalau preferred kepakai, cari kosong berikutnya di range 8080-8180."""
    lo = CONSTANTS["port_range_min"]
    hi = CONSTANTS["port_range_max"]
    candidates = [preferred] + [p for p in range(lo, hi + 1) if p != preferred]
    for port in candidates:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((CONSTANTS["bind_address"] if preferred == port else "0.0.0.0", port))
                return port
            except OSError:
                continue
    raise SystemExit("Nggak ada port kosong di range %d-%d" % (lo, hi))


def main():
    ap = argparse.ArgumentParser(description="RaaLay dev mock server")
    ap.add_argument("--port", type=int, default=CONSTANTS["default_port"])
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    port = find_free_port(args.port)
    server = ThreadingHTTPServer(("0.0.0.0", port), MockHandler)
    print("RaaLay mock server: http://127.0.0.1:%d/" % port)
    print("Frontend: %s" % FRONTEND_DIR)
    print("Login mock: username apapun (pakai 'host' buat role host) + password apapun.")
    print("Exception buat tes UI: username 'wronguser' -> 401 AUTH_FAILED (jalur rate limit).")
    if not args.no_browser:
        try:
            import webbrowser
            webbrowser.open("http://127.0.0.1:%d/" % port)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye.")


if __name__ == "__main__":
    main()
