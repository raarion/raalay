# paths.py — validasi + resolusi path, garis pertahanan path traversal (kontrak §3.1, §5.1)
import os

MAX_SEGMENT_BYTES = 255


class InvalidPath(Exception):
    """Path di-luar aturan kontrak -> INVALID_PATH (400)."""


def normalize_rel(raw):
    """Normalisasi path request jadi path relatif kontrak ("" = root).

    Aturan kontrak §3.1: tanpa leading slash, tanpa segmen '..', tanpa '\\',
    tanpa karakter kontrol, tiap segmen <= 255 byte.
    Raise InvalidPath kalau ngaco.
    """
    if raw is None:
        raise InvalidPath("path hilang")
    p = raw.replace("\\", "/")
    if "\x00" in p:
        raise InvalidPath("karakter kontrol")
    if any(ord(c) < 32 for c in p):
        raise InvalidPath("karakter kontrol")
    if p.startswith("/"):
        raise InvalidPath("leading slash")
    segs = [s for s in p.split("/") if s != ""]
    if any(s == ".." for s in segs):
        raise InvalidPath("segmen ..")
    # segmen '.' dibuang (harmless), tapi segmen lain dipertahankan persis
    segs = [s for s in segs if s != "."]
    for s in segs:
        if len(s.encode("utf-8")) > MAX_SEGMENT_BYTES:
            raise InvalidPath("segmen > 255 byte")
    return "/".join(segs)


def resolve_in_root(root, rel):
    """Resolve rel terhadap root + realpath prefix check (kontrak §5.1).

    Return path absolut yang dijamin di dalam root. Raise InvalidPath kalau
    lewat symlink/.. berhasil kabur keluar root.
    """
    root_real = os.path.realpath(root)
    candidate = os.path.join(root_real, rel) if rel else root_real
    real = os.path.realpath(candidate)
    if real != root_real and not real.startswith(root_real + os.sep):
        raise InvalidPath("keluar transfer root")
    return real


def safe_children(root, rel):
    """Listing level pertama; symlink yang nunjuk keluar root di-skip (kontrak §5.5)."""
    base = resolve_in_root(root, rel)
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for name in names:
        try:
            resolve_in_root(root, (rel + "/" + name) if rel else name)
        except InvalidPath:
            continue  # symlink keluar root -> skip
        out.append(name)
    return out
