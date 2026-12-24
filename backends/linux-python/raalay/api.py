# api.py — dispatch + handler endpoint /api/* (kontrak §2, §3)
import json
import os
import secrets
import threading
import urllib.parse
import socket
import time

from . import files as fsops
from . import config
from .auth import AuthManager, AuthError
from .paths import InvalidPath


class ApiError(Exception):
    """Error response standar kontrak §1.4."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class Api:
    """State aplikasi server: auth, hub WS, root transfer, info host."""

    def __init__(self, root, frontend_dir, password=None, platform="linux"):
        self.root = root
        self.frontend_dir = frontend_dir
        self.auth = AuthManager(password=password)
        self.stop_hook = None  # diisi main.py
        self.hub = None  # di-set server.py (WsHub)
        self.started_at = time.time()
        self.platform = platform
        self.host_name = socket.gethostname() or "HOST"
        self.host_ip = self._detect_lan_ip()
        self.port = config.CONSTANTS["default_port"]  # dioverride server.py
        self.ws_clients = []  # koneksi ws aktif (dipasang server.py)

    @staticmethod
    def _detect_lan_ip():
        """IP LAN yang (kira-kira) bisa diakses guest; fallback loopback."""
        for probe in ("10.255.255.255", "192.168.255.255", "172.16.255.255"):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(0)
                s.connect((probe, 1))
                ip = s.getsockname()[0]
                s.close()
                if ip and not ip.startswith("127."):
                    return ip
            except OSError:
                continue
        try:
            ip = socket.gethostbyname(socket.gethostname())
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        return "127.0.0.1"

    # ---- helpers ----
    def _info(self, port):
        c = config.CONSTANTS
        caps = {
            "upload": True, "download": True, "edit_text": True,
            "preview_text": True, "preview_image": True, "preview_video": True,
            "preview_audio": True, "preview_pdf": True,
            "mkdir": True, "rename": True, "delete": True,
            "qr_pairing": True, "websocket": True,
            "max_upload_bytes": c["max_upload_bytes"],
        }
        if self.platform == "android":
            caps["preview_pdf"] = False  # kontrak §1.6
        return {
            "app": c["app"],
            "version": c["version"],
            "contract_version": c["contract_version"],
            "platform": self.platform,
            "host_name": self.host_name,
            "host_ip": self.host_ip,
            "port": port,
            "requires_auth": True,
            "auth_methods": c["auth_methods"],
            "capabilities": caps,
            "transfer_dir_display": "~/" + c["transfer_dir_name"],
        }

    def broadcast(self, event, data):
        if self.hub:
            self.hub.broadcast(event, data)

    def _require_session(self, handler):
        """Auth: Bearer header atau ?token= (kontrak §1.3)."""
        token = None
        auth = handler.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        if not token:
            token = (handler.query.get("token") or [None])[0]
        sess = self.auth.validate(token)
        if not sess:
            raise ApiError(401, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
        return sess

    def _read_json(self, handler):
        length = int(handler.headers.get("Content-Length") or 0)
        if length > (1 << 22):  # 4 MiB: cukup buat body JSON 2 MiB + overhead
            raise ApiError(413, "TOO_LARGE", "Body kegedean")
        raw = handler.rfile.read(length) if length else b""
        if not raw:
            raise ApiError(400, "INVALID_BODY", "Body JSON kosong")
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "INVALID_BODY", "JSON rusak")
        if not isinstance(obj, dict):
            raise ApiError(400, "INVALID_BODY", "Body harus objek JSON")
        return obj

    def _map_fs_error(self, e):
        if isinstance(e, (InvalidPath, fsops.InvalidPath)):
            return ApiError(400, "INVALID_PATH", str(e) or "Path nggak valid")
        if isinstance(e, fsops.FilesError):
            return ApiError(e.status, e.code, e.message)
        if isinstance(e, AuthError):
            return ApiError(401, e.code, e.message)
        return ApiError(500, "INTERNAL", "Error server nggak terduga")

    # ---- dispatch ----
    def dispatch(self, handler, path, method):
        """Return True kalau path di-handle; raise ApiError sesuai kontrak."""
        q = handler.query

        # --- publik (tanpa auth, kontrak §1.3) ---
        if path == "/api/health" and method == "GET":
            handler.reply_json(200, {
                "ok": True,
                "uptime_seconds": int(time.time() - self.started_at),
            })
            return True

        if path == "/api/info" and method == "GET":
            handler.reply_json(200, self._info(handler.server.server_address[1]))
            return True

        if path == "/api/auth/login" and method == "POST":
            ip = handler.client_address[0]
            data = self._read_json(handler)  # JSON rusak / field hilang -> 400 dulu
            if "password" not in data:
                raise ApiError(400, "INVALID_BODY", "Field wajib hilang")
            if self.auth.rate_limited(ip):
                raise ApiError(429, "RATE_LIMITED", "Kebanyakan percobaan. Coba lagi semenit.")
            username = (data.get("username") or "").strip()
            password = data.get("password") or ""
            # host = login dari loopback (kontrak §2.3); guest dari LAN
            role = "host" if ip.startswith("127.") or ip == "::1" else "guest"
            if not password or password != self.auth.password:
                self.auth.record_fail(ip)
                raise ApiError(401, "AUTH_FAILED", "Username atau password salah")
            token, expires = self.auth.issue(role, username or ("host" if role == "host" else "guest"))
            handler.reply_json(200, {"token": token, "expires_at": expires, "role": role})
            return True

        if path == "/api/auth/qr" and method == "POST":
            data = self._read_json(handler)
            code = data.get("qr_code")
            if not code:
                raise ApiError(400, "INVALID_BODY", "qr_code wajib ada")
            try:
                token, expires = self.auth.qr_exchange(code)  # AuthError -> 401
            except AuthError as e:
                raise ApiError(401, e.code, e.message)
            handler.reply_json(200, {"token": token, "expires_at": expires, "role": "guest"})
            return True

        # --- protected ---
        sess = self._require_session(handler)

        if path == "/api/auth/qr/generate" and method == "GET":
            if sess["role"] != "host":
                raise ApiError(403, "FORBIDDEN", "Cuma host yang boleh")
            payload = self.auth.qr_generate(self.host_ip, handler.server.server_address[1])
            handler.reply_json(200, payload)
            return True

        # --- khusus host di komputer ini (Linux) ---
        if (path, method) in (("/api/host/access", "GET"), ("/api/host/stop", "POST")):
            ip = handler.client_address[0]
            if sess["role"] != "host" or not (ip.startswith("127.") or ip == "::1"):
                raise ApiError(403, "FORBIDDEN", "Cuma host yang boleh")
            if method == "GET":
                handler.reply_json(200, {
                    "password": self.auth.password,
                    "lan_url": "http://%s:%d/" % (self.host_ip, handler.server.server_address[1]),
                })
                return True
            handler.reply_empty(204)
            if self.stop_hook:
                # jeda dikit biar response sempat terkirim
                threading.Timer(0.3, self.stop_hook).start()
            return True

        if path == "/api/auth/logout" and method == "POST":
            # token boleh dari Bearer header ATAU query (kontrak §1.3)
            token = None
            auth = handler.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth[7:].strip()
            if not token:
                token = (handler.query.get("token") or [None])[0]
            if token:
                self.auth.revoke(token)
            handler.reply_empty(204)
            return True

        if path == "/api/auth/me" and method == "GET":
            handler.reply_json(200, {
                "role": sess["role"],
                "username": sess["username"],
                "expires_at": sess["expires_at"],
            })
            return True

        if path == "/api/files" and method == "GET":
            try:
                include_hidden = (q.get("include_hidden") or ["false"])[0].lower() in ("1", "true")
                payload = fsops.list_dir(self.root, (q.get("path") or [""])[0], include_hidden)
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            handler.reply_json(200, payload)
            return True

        if path == "/api/files/download" and method == "GET":
            self._download(handler)
            return True

        if path == "/api/files/content" and method == "GET":
            try:
                payload = fsops.read_text(self.root, (q.get("path") or [""])[0])
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            handler.reply_json(200, payload)
            return True

        if path == "/api/files/content" and method == "PUT":
            data = self._read_json(handler)
            if "path" not in data or "content" not in data:
                raise ApiError(400, "INVALID_BODY", "Field wajib hilang")
            try:
                payload = fsops.write_text(
                    self.root, data["path"], data["content"], data.get("if_modified_since")
                )
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            self.broadcast("file.changed", {"path": payload["path"], "action": "modified"})
            handler.reply_json(200, payload)
            return True

        if path == "/api/files/upload" and method == "POST":
            self._upload(handler)
            return True

        if path == "/api/files" and method == "DELETE":
            try:
                raw_path = (q.get("path") or [""])[0]
                recursive = (q.get("recursive") or ["false"])[0].lower() in ("1", "true")
                fsops.delete(self.root, raw_path, recursive)
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            self.broadcast("file.changed", {"path": raw_path, "action": "deleted"})
            handler.reply_empty(204)
            return True

        if path == "/api/files/mkdir" and method == "POST":
            data = self._read_json(handler)
            if not data.get("path"):
                raise ApiError(400, "INVALID_BODY", "path wajib ada")
            try:
                payload = fsops.mkdir(self.root, data["path"])
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            self.broadcast("file.changed", {"path": payload["path"], "action": "created"})
            handler.reply_json(201, payload)
            return True

        if path == "/api/files/rename" and method == "POST":
            data = self._read_json(handler)
            if "from" not in data or "to" not in data:
                raise ApiError(400, "INVALID_BODY", "Field wajib hilang")
            try:
                payload = fsops.rename(self.root, data["from"], data["to"])
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            self.broadcast("file.changed", {"path": payload["to"], "action": "created"})
            handler.reply_json(200, payload)
            return True

        if path == "/api/files/stat" and method == "GET":
            try:
                payload = fsops.stat_entry(self.root, (q.get("path") or [""])[0])
            except (InvalidPath, fsops.FilesError) as e:
                raise self._map_fs_error(e)
            handler.reply_json(200, payload)
            return True

        raise ApiError(404, "NOT_FOUND", "Endpoint nggak ada")

    # ---- streaming download dgn range (kontrak §3.3) ----
    def _download(self, handler):
        q = handler.query
        raw_path = (q.get("path") or [""])[0]
        inline = (q.get("inline") or ["false"])[0].lower() in ("1", "true")
        range_header = handler.headers.get("Range")
        try:
            real, name, mime, total, rng = fsops.open_download(self.root, raw_path, range_header)
        except fsops.RangeError as e:
            handler.send_response(416)
            handler.send_header("Content-Range", "bytes */%d" % e.total)
            handler.send_cors()
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        except (InvalidPath, fsops.FilesError) as e:
            raise self._map_fs_error(e)

        if rng:
            start, end = rng
            length = end - start + 1
        else:
            start, length = 0, total  # penuh, mulai dari 0

        handler.send_response(206 if rng else 200)
        handler.send_header("Content-Type", mime)
        handler.send_header("Accept-Ranges", "bytes")  # wajib buat seek video/audio
        if rng:
            handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
        disp = "inline" if inline else "attachment"
        safe_name = name.replace('"', "'").replace("\r", "").replace("\n", "")
        # header HTTP cuma aman ASCII: fallback + filename* (RFC 5987)
        ascii_name = "".join(c if 32 <= ord(c) < 127 else "_" for c in safe_name)
        handler.send_header("Content-Disposition", "%s; filename=\"%s\"; filename*=UTF-8''%s" % (
            disp, ascii_name, urllib.parse.quote(name, safe="", errors="replace")))
        handler.send_header("X-Content-Type-Options", "nosniff")
        if mime == "image/svg+xml":
            # SVG bisa bawa <script>: jangan jalan di origin aplikasi
            handler.send_header("Content-Security-Policy",
                                "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:")
        handler.send_cors()
        handler.send_header("Content-Length", str(length))
        handler.end_headers()

        if handler.command == "HEAD":
            return
        with open(real, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break  # file menyusut di tengah jalan (race); tutup apa adanya
                handler.wfile.write(chunk)
                remaining -= len(chunk)

    # ---- multipart streaming upload (kontrak §3.4) ----
    def _upload(self, handler):
        ctype = handler.headers.get("Content-Type", "")
        if not ctype.startswith("multipart/form-data"):
            raise ApiError(400, "INVALID_BODY", "Wajib multipart/form-data")
        max_bytes = config.CONSTANTS["max_upload_bytes"]
        length = int(handler.headers.get("Content-Length") or 0)
        if length > max_bytes + (1 << 20):
            # body lebih besar dari batas + overhead form -> tolak tanpa baca
            raise ApiError(413, "TOO_LARGE", "Kelebihan max_upload_bytes")
        reader = fsops.LimitedReader(handler.rfile, length)
        tmp_dir = self.root

        def on_file_start(field_name, filename):
            # acak per part: request paralel nggak boleh berbagi tmp file
            return os.path.join(
                tmp_dir, ".raalay-upload-%s.tmp" % secrets.token_hex(16)
            )

        try:
            parts = fsops.parse_multipart_stream(reader, ctype, max_bytes, on_file_start)
        except fsops.FilesError as e:
            raise ApiError(e.status, e.code, e.message)
        except fsops.InvalidPath:
            raise ApiError(400, "INVALID_PATH", "Path nggak valid")

        file_part = None
        target_dir = ""
        override_name = None
        overwrite = False
        for p in parts:
            if p.name == "file" and file_part is None:
                file_part = p  # part file pertama yang dipakai
            elif p.name == "path":
                target_dir = p.value.decode("utf-8", "replace").strip()
            elif p.name == "name":
                override_name = p.value.decode("utf-8", "replace").strip()
            elif p.name == "overwrite":
                overwrite = p.value.decode("utf-8", "replace").strip().lower() in ("1", "true")

        if file_part is None or not file_part.file_path:
            for p in parts:  # buang semua tmp yang sempat ditulis
                if p.file_path:
                    fsops.discard_tmp(p.file_path)
            raise ApiError(400, "INVALID_BODY", "Part file wajib ada")

        try:
            payload = fsops.upload(
                self.root, target_dir, override_name,
                file_part.file_path, file_part.filename, overwrite,
            )
        except (InvalidPath, fsops.FilesError) as e:
            fsops.discard_tmp(file_part.file_path)
            raise self._map_fs_error(e)
        finally:
            # part file lain (kalau client kirim >1): buang tmp-nya
            for p in parts:
                if p is not file_part and p.file_path:
                    fsops.discard_tmp(p.file_path)

        self.broadcast("file.changed", {
            "path": payload["path"],
            "action": "created",
            "upload_id": "",
            "size": payload["size"],
        })
        handler.reply_json(201, payload)