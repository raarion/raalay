# auth.py — token store in-memory, rate limit, QR pairing (kontrak §2.3-§2.7)
import secrets
import string
import threading
import time
from collections import deque

from . import config


class AuthError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class AuthManager:
    def __init__(self, password=None):
        self._lock = threading.Lock()
        self._tokens = {}      # token -> {role, username, expires_at}
        self._qr = {}          # code -> {expires_at, used}
        self._fails = {}       # ip -> deque[timestamps] (login gagal)
        c = config.CONSTANTS
        self._token_ttl = c["token_ttl_seconds"]
        self._host_ttl = c["host_token_ttl_seconds"]
        self._qr_ttl = c["qr_code_ttl_seconds"]
        self._qr_prefix = c["qr_code_prefix"]
        self._rl_max = c["login_rate_limit_attempts"]
        self._rl_window = c["login_rate_limit_window_seconds"]
        # password host: 8 karakter acak (docs ideas §2.3A), bisa dioverride env/arg
        self.password = password or self._gen_password()
        self.ws_revoked_hook = None  # dipanggil saat revoke (buat tutup WS)

    @staticmethod
    def _gen_password():
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(8))

    # ---- token ----
    def issue(self, role, username):
        ttl = self._host_ttl if role == "host" else self._token_ttl
        token = secrets.token_urlsafe(32)  # >= 32 byte entropy (kontrak §5.2)
        expires = int(time.time()) + ttl
        with self._lock:
            self._tokens[token] = {"role": role, "username": username, "expires_at": expires}
        return token, expires

    def validate(self, token):
        if not token:
            return None
        with self._lock:
            sess = self._tokens.get(token)
            if not sess:
                return None
            if sess["expires_at"] < time.time():
                del self._tokens[token]  # expiry ditegakkan (kontrak §5.4)
                return None
            return dict(sess)

    def revoke(self, token):
        with self._lock:
            self._tokens.pop(token, None)

    def revoke_all(self):
        with self._lock:
            self._tokens.clear()

    # ---- rate limit: hitung percobaan login GAGAL per IP (kontrak §5.4) ----
    def rate_limited(self, ip):
        now = time.time()
        with self._lock:
            dq = self._fails.setdefault(ip, deque())
            while dq and dq[0] < now - self._rl_window:
                dq.popleft()
            return len(dq) >= self._rl_max

    def record_fail(self, ip):
        with self._lock:
            self._fails.setdefault(ip, deque()).append(time.time())

    # ---- QR pairing (kontrak §2.4, §2.5; docs ideas D5, D11) ----
    def qr_generate(self, host_ip, port):
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        def rand6():
            return "".join(secrets.choice(alphabet) for _ in range(6))
        code = self._qr_prefix + rand6() + "-" + rand6()
        expires = int(time.time()) + self._qr_ttl
        qr_url = "http://%s:%d/?qr=%s" % (host_ip, port, code)
        with self._lock:
            # buang kode kadaluarsa biar dict nggak bengkak
            now = time.time()
            for k in [k for k, v in self._qr.items() if v["expires_at"] < now]:
                del self._qr[k]
            self._qr[code] = {"expires_at": expires, "used": False}
        return {"qr_code": code, "qr_url": qr_url, "expires_at": expires}

    def qr_exchange(self, code):
        """Tukar kode QR -> token guest. Single-use, TTL 10 menit."""
        with self._lock:
            entry = self._qr.get(code)
            if not entry or entry["used"] or entry["expires_at"] < time.time():
                raise AuthError(
                    "AUTH_FAILED",
                    "Kode QR nggak dikenal, udah kepakai, atau kadaluarsa",
                )
            entry["used"] = True
        return self.issue("guest", "guest")
