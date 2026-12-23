# ws.py — WebSocket RFC6455 minimal: handshake, framing, ping/pong, broadcast (kontrak §4)
import base64
import hashlib
import json
import struct
import threading

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_TEXT = 0x1
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


class WsHub:
    """Registry klien + broadcast thread-safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self._clients = []  # list of Connection

    def register(self, conn):
        with self._lock:
            self._clients.append(conn)

    def unregister(self, conn):
        with self._lock:
            if conn in self._clients:
                self._clients.remove(conn)

    def broadcast(self, event, data):
        msg = json.dumps({"event": event, "data": data})
        with self._lock:
            clients = list(self._clients)
        for conn in clients:
            try:
                conn.send_text(msg)
            except OSError:
                self.unregister(conn)

    def shutdown_all(self):
        """Server shutdown -> tutup semua dgn code 1001 (kontrak §4.3)."""
        with self._lock:
            clients = list(self._clients)
        for conn in clients:
            conn.close(1001)


def accept_key(key):
    digest = hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def send_frame(sock, opcode, payload):
    header = bytearray([0x80 | opcode])  # FIN + opcode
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


class Connection:
    """Satu koneksi WS yang udah di-upgrade, dijalankan di thread sendiri."""

    def __init__(self, sock, rfile, hub, on_shutdown_check=None):
        self.sock = sock
        self.rfile = rfile
        self.hub = hub
        self.alive = True

    def send_text(self, text):
        send_frame(self.sock, OP_TEXT, text.encode("utf-8"))

    def close(self, code=1000):
        if not self.alive:
            return
        self.alive = False
        try:
            send_frame(self.sock, OP_CLOSE, struct.pack(">H", code))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.hub.unregister(self)

    def _read_frame(self):
        """Return (opcode, payload) atau None kalau koneksi putus."""
        hdr = self.rfile.read(2)
        if not hdr or len(hdr) < 2:
            return None
        opcode = hdr[0] & 0x0F
        masked = bool(hdr[1] & 0x80)
        length = hdr[1] & 0x7F
        if length == 126:
            ext = self.rfile.read(2)
            if len(ext) < 2:
                return None
            length = struct.unpack(">H", ext)[0]
        elif length == 127:
            ext = self.rfile.read(8)
            if len(ext) < 8:
                return None
            length = struct.unpack(">Q", ext)[0]
        if length > 8 * 1024 * 1024:
            return None  # frame gila -> putus
        mask = self.rfile.read(4) if masked else b"\x00\x00\x00\x00"
        data = self.rfile.read(length) if length else b""
        if masked and data:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        return opcode, data

    def serve_forever(self, on_message):
        """Loop baca frame; callback on_message(obj) buat action dari client."""
        try:
            while self.alive:
                frame = self._read_frame()
                if frame is None:
                    return
                opcode, payload = frame
                if opcode == OP_CLOSE:
                    self.close(1000)
                    return
                if opcode == OP_PING:
                    send_frame(self.sock, OP_PONG, payload)
                    continue
                if opcode == OP_TEXT:
                    try:
                        obj = json.loads(payload.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    on_message(obj)
                # opcode lain (binary, pong): diabaikan
        except (OSError, ValueError):
            pass
        finally:
            self.alive = False
            self.hub.unregister(self)
