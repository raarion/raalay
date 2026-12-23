# files.py — operasi file asli + path safety + range + multipart streaming (kontrak §3)
import os
import re
import shutil
import tempfile
import threading
import time

from .paths import InvalidPath, normalize_rel, resolve_in_root, safe_children
from . import config

MAX_SEGMENT_BYTES = 255
_FINALIZE_LOCK = threading.Lock()


class FilesError(Exception):
    """Error operasi file dgn kode kontrak §1.4."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# ------------------------------------------------------------------ kinds ----
EXT_KIND = {
    "txt": "text", "md": "text", "json": "text", "csv": "text", "log": "text",
    "xml": "text", "yml": "text", "yaml": "text", "js": "text", "css": "text",
    "py": "text", "html": "text", "ini": "text", "conf": "text", "sh": "text",
    "toml": "text", "rs": "text", "kt": "text", "java": "text", "c": "text",
    "h": "text", "cpp": "text", "go": "text", "sql": "text", "gitignore": "text",
    "png": "image", "jpg": "image", "jpeg": "image", "gif": "image",
    "webp": "image", "bmp": "image", "svg": "image", "ico": "image",
    "mp4": "video", "webm": "video", "mkv": "video", "mov": "video", "avi": "video",
    "mp3": "audio", "wav": "audio", "ogg": "audio", "flac": "audio", "m4a": "audio",
    "pdf": "pdf",
    "zip": "archive", "tar": "archive", "gz": "archive", "tgz": "archive",
    "bz2": "archive", "xz": "archive", "rar": "archive", "7z": "archive",
}


def file_kind(name):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return EXT_KIND.get(ext, "other")


def mime_for(name):
    kind = file_kind(name)
    by_kind = {
        "text": "text/plain; charset=utf-8",
        "pdf": "application/pdf",
    }
    # teks spesifik biar render browser bener
    lower = name.lower()
    if lower.endswith(".html") or lower.endswith(".htm"):
        # html dilayani sebagai text/plain biar nggak dieksekusi di konteks host
        return "text/plain; charset=utf-8"
    if lower.endswith(".svg"):
        return "image/svg+xml"
    if lower.endswith(".json"):
        return "application/json"
    if lower.endswith(".webm"):
        return "video/webm"
    if lower.endswith(".mp4"):
        return "video/mp4"
    if lower.endswith(".webp"):
        return "image/webp"
    return by_kind.get(kind, "application/octet-stream")


# ------------------------------------------------------------------ helpers ----
def _validate_name(raw):
    """Nama file upload/rename: nolak /, \\, .., karakter kontrol (docs ideas §5.1)."""
    if not raw:
        raise FilesError(400, "INVALID_PATH", "Nama file kosong")
    if raw in (".", "..") or "\\" in raw or "/" in raw:
        raise FilesError(400, "INVALID_PATH", "Nama file nggak valid")
    if "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise FilesError(400, "INVALID_PATH", "Nama file nggak valid")
    if len(raw.encode("utf-8")) > MAX_SEGMENT_BYTES:
        raise FilesError(400, "INVALID_PATH", "Nama file terlalu panjang")
    return raw


def _stat_payload(root, rel, real):
    name = rel.rsplit("/", 1)[-1]
    st = os.stat(real)
    is_dir = os.path.isdir(real)
    payload = {
        "name": name,
        "path": rel,
        "type": "directory" if is_dir else "file",
        "size": None if is_dir else st.st_size,
        "modified_at": int(st.st_mtime),
        "readable": os.access(real, os.R_OK),
        "writable": os.access(real, os.W_OK),
    }
    if not is_dir:
        payload["kind"] = file_kind(name)
    return payload


# ------------------------------------------------------------------ listing ----
def list_dir(root, raw_rel, include_hidden):
    rel = normalize_rel(raw_rel)
    real = resolve_in_root(root, rel)
    if not os.path.isdir(real):
        if os.path.exists(real):
            raise FilesError(404, "NOT_FOUND", "Bukan direktori")
        raise FilesError(404, "NOT_FOUND", "Direktori nggak ada")
    entries = []
    for name in safe_children(root, rel):
        if name.startswith(".") and not include_hidden:
            continue  # dotfile hidden default (kontrak §3.1)
        child_rel = (rel + "/" + name) if rel else name
        try:
            child_real = resolve_in_root(root, child_rel)
            entries.append(_stat_payload(root, child_rel, child_real))
        except (InvalidPath, OSError):
            continue  # race / symlink keluar root -> skip (kontrak §5.5)
    return {"path": rel, "entries": entries}


def stat_entry(root, raw_rel):
    rel = normalize_rel(raw_rel)
    real = resolve_in_root(root, rel)
    if not os.path.exists(real):
        raise FilesError(404, "NOT_FOUND", "Nggak ada")
    return _stat_payload(root, rel, real)


# ------------------------------------------------------------------ download ----
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def parse_range(header, total):
    """Parse Range header kontrak §3.3. Return (start, end) atau raise RangeError.

    bytes=START-END | bytes=START- | bytes=-N (N byte terakhir).
    """
    if not header:
        return None
    s = header.strip()
    if not s.startswith("bytes="):
        return None  # range unit lain -> abaikan (RFC 7233), kirim penuh
    m = _RANGE_RE.match(s)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise RangeError(total)  # bytes= tapi sintaks ngaco -> 416, selaras Rust/mock (kontrak §3.3)
    first, last = m.group(1), m.group(2)
    if first == "":
        # bytes=-N -> N byte terakhir
        n = int(last)
        if n <= 0:
            raise RangeError(total)
        start = max(0, total - n)
        end = total - 1
    else:
        start = int(first)
        end = total - 1 if last == "" else min(int(last), total - 1)
        if start > end or start >= total:
            raise RangeError(total)
    return start, end


class RangeError(Exception):
    """Range nggak bisa dipenuhi -> 416 (kontrak §3.3)."""

    def __init__(self, total):
        super().__init__("range not satisfiable")
        self.total = total


def open_download(root, raw_rel, range_header):
    """Buka file buat streaming download. Return (path, name, mime, total, slice)."""
    rel = normalize_rel(raw_rel)
    real = resolve_in_root(root, rel)
    if not os.path.isfile(real):  # direktori juga NOT_FOUND (kontrak §3.3)
        raise FilesError(404, "NOT_FOUND", "File nggak ada")
    total = os.path.getsize(real)
    name = rel.rsplit("/", 1)[-1]
    mime = mime_for(name)
    try:
        rng = parse_range(range_header, total)
    except RangeError:
        raise
    return real, name, mime, total, rng


# ------------------------------------------------------------------ text ----
def read_text(root, raw_rel):
    rel = normalize_rel(raw_rel)
    real = resolve_in_root(root, rel)
    if not os.path.isfile(real):
        raise FilesError(404, "NOT_FOUND", "File nggak ada")
    size = os.path.getsize(real)
    if size > config.CONSTANTS["max_text_edit_bytes"]:
        raise FilesError(413, "TOO_LARGE", "File > 2 MiB, edit teks nggak didukung")
    with open(real, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8")  # strict (kontrak §3.5)
    except UnicodeDecodeError:
        raise FilesError(400, "INVALID_BODY", "File bukan teks UTF-8 yang valid")
    return {
        "path": rel,
        "content": text,
        "encoding": "utf-8",
        "size": size,
        "modified_at": int(os.stat(real).st_mtime),
    }


def write_text(root, raw_rel, content, if_modified_since):
    rel = normalize_rel(raw_rel)
    real = resolve_in_root(root, rel)
    if not os.path.isfile(real):
        raise FilesError(404, "NOT_FOUND", "File harus udah ada; bikin baru lewat upload")
    if not isinstance(content, str):
        raise FilesError(400, "INVALID_BODY", "content harus string")
    data = content.encode("utf-8")
    if len(data) > config.CONSTANTS["max_text_edit_bytes"]:
        raise FilesError(413, "TOO_LARGE", "Konten > 2 MiB")
    st = os.stat(real)
    if if_modified_since is not None:
        try:
            ims = int(if_modified_since)
        except (TypeError, ValueError):
            raise FilesError(400, "INVALID_BODY", "if_modified_since harus angka")
        if ims != int(st.st_mtime):
            raise FilesError(409, "CONFLICT", "File berubah sejak terakhir dibaca")
    # tulis ke tmp lalu ganti atomik: gagal di tengah nggak merusak file lama
    fd, tmp = tempfile.mkstemp(prefix=".raalay-edit-", suffix=".tmp", dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(real, tmp)
        os.replace(tmp, real)
    except BaseException:
        discard_tmp(tmp)
        raise
    mtime = int(os.stat(real).st_mtime)
    return {"path": rel, "size": len(data), "modified_at": mtime}


# ------------------------------------------------------------------ upload ----
class LimitedReader:
    """Pembungkus rfile yang nggak pernah baca lewat Content-Length.

    Tanpa ini, read(65536) bakal nge-block sampai 64KB/EOF — request kecil
    langsung macet (bug klasik http.server dgn keep-alive).
    """

    def __init__(self, rfile, remaining):
        self._rfile = rfile
        self.remaining = max(0, remaining)

    def read(self, n):
        if self.remaining <= 0:
            return b""
        n = min(n, self.remaining)
        data = self._rfile.read(n)
        self.remaining -= len(data)
        return data


class MultipartPart:
    """Satu part hasil parse streaming."""

    def __init__(self, name, filename):
        self.name = name
        self.filename = filename
        self.value = b""        # buat field kecil (path/name/overwrite)
        self.file_path = None   # buat part file (di-disposisi caller)


def parse_multipart_stream(rfile, content_type, max_bytes, on_file_start):
    """Parser multipart/form-data STREAMING (nggak muat body di RAM).

    - rfile: stream body request
    - content_type: header Content-Type penuh
    - max_bytes: batas ukuran part file (TOO_LARGE kalau lewat)
    - on_file_start(field_name, filename) -> path tmp file, atau None
      kalau balik None part file dibuang ke memori (harusnya nggak kejadian)

    Return list[MultipartPart]. File ditulis ke tmp file (partial dibuang
    otomatis kalau error/abort — kontrak §6.3).
    """
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise FilesError(400, "INVALID_BODY", "Boundary multipart nggak ada")
    boundary = m.group(1).encode("latin-1")
    delimiter = b"\r\n--" + boundary

    parts = []
    chunk_size = 65536

    def read_until_delim(buf, sink=None, limit=None):
        """Baca stream sampai delimiter ketemu. Return (sisa_buf, data, ketemu).

        sink(bytes) buat emit data; balikin False buat abort.
        """
        total = 0
        while True:
            idx = buf.find(delimiter)
            if idx != -1:
                if sink and idx:
                    sink(buf[:idx])
                    total += idx
                return buf[idx + len(delimiter):], buf[:idx], True, total
            keep = len(delimiter) - 1
            if len(buf) > keep:
                emit_len = len(buf) - keep
                if sink:
                    sink(buf[:emit_len])
                    total += emit_len
                buf = buf[emit_len:]
            chunk = rfile.read(chunk_size)
            if not chunk:
                return buf, buf, False, total
            buf += chunk
            if limit and total > limit:
                raise TooLargeSignal()

    class TooLargeSignal(Exception):
        pass

    def read_headers(buf):
        """Return (head, sisa_buf) setelah blok header dipisah dari data."""
        while True:
            idx = buf.find(b"\r\n\r\n")
            if idx != -1:
                return buf[:idx], buf[idx + 4:]
            chunk = rfile.read(chunk_size)
            if not chunk:
                raise FilesError(400, "INVALID_BODY", "Multipart rusak (headers)")
            buf += chunk

    def read_line(buf, max_len=8192):
        while True:
            idx = buf.find(b"\r\n")
            if idx != -1:
                return buf[idx + 2:], buf[:idx]
            if len(buf) > max_len:
                raise FilesError(400, "INVALID_BODY", "Multipart rusak (line)")
            chunk = rfile.read(chunk_size)
            if not chunk:
                raise FilesError(400, "INVALID_BODY", "Multipart rusak (eof)")
            buf += chunk

    # ---- preamble: baca baris sampai boundary pertama ----
    first = b"--" + boundary
    buf = b""
    while True:
        buf, line = read_line(buf)
        if line == first:
            break
        # baris preamble: lanjut (rare, tapi legal)

    # ---- parts ----
    while True:
        head, buf = read_headers(buf)
        headers = {}
        for h in head.split(b"\r\n"):
            if b":" in h:
                k, v = h.split(b":", 1)
                headers[k.strip().lower().decode("latin-1")] = v.strip().decode("utf-8", "replace")
        disp = headers.get("content-disposition", "")
        name_m = re.search(r'name="([^"]*)"', disp)
        file_m = re.search(r'filename="([^"]*)"', disp)
        field_name = name_m.group(1) if name_m else ""
        filename = file_m.group(1) if file_m else None

        if filename is not None:
            # part file: stream ke tmp file dgn batas max_bytes
            tmp_path = on_file_start(field_name, filename)
            fh = open(tmp_path, "wb") if tmp_path else None
            written = [0]

            def sink(data, fh=fh, written=written):
                written[0] += len(data)
                if written[0] > max_bytes:
                    raise TooLargeSignal()
                if fh:
                    fh.write(data)

            try:
                buf, _, found, _ = read_until_delim(buf, sink)
            except TooLargeSignal:
                if fh:
                    fh.close()
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise FilesError(413, "TOO_LARGE", "Kelebihan max_upload_bytes")
            if fh:
                fh.close()
            if not found:
                # body kepotong -> partial dibuang (kontrak §6.3)
                if tmp_path:
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise FilesError(400, "INVALID_BODY", "Multipart kepotong")
            part = MultipartPart(field_name, filename)
            part.file_path = tmp_path
            part.size = written[0]
            parts.append(part)
        else:
            # field biasa: kecil, simpan di memori (cap 64 KiB biar aman)
            acc = []

            def sink2(data, acc=acc):
                acc.append(data)
                if sum(len(x) for x in acc) > 65536:
                    raise TooLargeSignal()

            try:
                buf, data, found, _ = read_until_delim(buf, sink2)
            except TooLargeSignal:
                raise FilesError(400, "INVALID_BODY", "Field terlalu besar")
            if not found:
                raise FilesError(400, "INVALID_BODY", "Multipart kepotong")
            part = MultipartPart(field_name, None)
            part.value = b"".join(acc)
            parts.append(part)

        # setelah delimiter: b"\r\n" -> part baru, b"--" -> closing
        if buf[:2] == b"--":
            break  # closing boundary, parse selesai
        if buf[:2] == b"\r\n":
            buf = buf[2:]
            continue  # lanjut part berikut
        raise FilesError(400, "INVALID_BODY", "Multipart rusak (delimiter)")

    return parts


def upload(root, raw_dir, name_override, tmp_path, original_name, overwrite):
    """Finalisasi upload: pindahkan tmp file ke target (nama udah divalidasi)."""
    rel_dir = normalize_rel(raw_dir or "")
    name = _validate_name(name_override or original_name or "")
    rel = (rel_dir + "/" + name) if rel_dir else name
    real = resolve_in_root(root, rel)
    target_dir = os.path.dirname(real)
    if not os.path.isdir(target_dir):
        raise FilesError(404, "NOT_FOUND", "Direktori target nggak ada")
    with _FINALIZE_LOCK:
        if os.path.exists(real) and not overwrite:
            raise FilesError(409, "CONFLICT", "Target udah ada")
        # pindah atomik ke target
        os.replace(tmp_path, real)
    st = os.stat(real)
    return {
        "path": rel,
        "name": name,
        "size": st.st_size,
        "modified_at": int(st.st_mtime),
    }


def discard_tmp(tmp_path):
    try:
        os.remove(tmp_path)
    except OSError:
        pass


# ------------------------------------------------------------------ mutasi ----
def delete(root, raw_rel, recursive):
    rel = normalize_rel(raw_rel)
    if rel == "":
        raise FilesError(400, "INVALID_PATH", "Nggak boleh hapus transfer root")
    real = resolve_in_root(root, rel)
    if not os.path.exists(real):
        raise FilesError(404, "NOT_FOUND", "Nggak ada")
    if os.path.isdir(real):
        if not recursive:
            # kontrak §3.7: nggak kosong -> CONFLICT; selalu nolak non-rekursif
            try:
                next(os.scandir(real))
                raise FilesError(409, "CONFLICT", "Direktori nggak kosong")
            except StopIteration:
                raise FilesError(400, "INVALID_BODY", "Hapus direktori wajib recursive=true")
        shutil.rmtree(real)
    else:
        os.remove(real)


def mkdir(root, raw_rel):
    rel = normalize_rel(raw_rel)
    if not rel:
        raise FilesError(400, "INVALID_PATH", "Path kosong")
    real = resolve_in_root(root, rel)
    if os.path.exists(real):
        raise FilesError(409, "CONFLICT", "Udah ada")
    os.makedirs(real, exist_ok=False)
    return {"path": rel, "created_at": int(time.time())}


def rename(root, raw_from, raw_to):
    src = normalize_rel(raw_from)
    dst = normalize_rel(raw_to)
    if not src or not dst:
        raise FilesError(400, "INVALID_PATH", "Path kosong")
    src_real = resolve_in_root(root, src)
    dst_real = resolve_in_root(root, dst)
    if not os.path.exists(src_real):
        raise FilesError(404, "NOT_FOUND", "Sumber nggak ada")
    if os.path.exists(dst_real):
        raise FilesError(409, "CONFLICT", "Target udah ada")
    os.renames(src_real, dst_real)  # bikin direktori induk kalau perlu
    return {"from": src, "to": dst}