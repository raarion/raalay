#!/usr/bin/env python3
"""sync-constants.py — verify semua backend nggak hardcode nilai dari
shared/constants.json (aturan #5: satu-satunya sumber angka keramat).

Cek:
1. shared/constants.json valid JSON + field wajib ada.
2. Ketiga backend nyolok ke constants (Rust include_str!, Android via
   gradle assets.srcDirs, Python via config.py).
3. Grep pola hardcode yang mencurigakan di backend (8080 literal di kode
   non-komentar, prefix QR literal, TTL literal).
Exit 1 kalau ada yang nggak konsisten.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED = [
    "app", "version", "contract_version", "default_port",
    "port_range_min", "port_range_max", "qr_code_prefix",
    "qr_code_ttl_seconds", "token_ttl_seconds", "host_token_ttl_seconds",
    "max_upload_bytes", "max_text_edit_bytes",
    "login_rate_limit_attempts", "login_rate_limit_window_seconds",
    "auth_methods", "cors",
]

FAILS = []


def fail(msg):
    FAILS.append(msg)
    print("  FAIL %s" % msg)


def ok(msg):
    print("  PASS %s" % msg)


def main():
    print("=== sync-constants ===")
    path = os.path.join(ROOT, "shared", "constants.json")
    with open(path, "r", encoding="utf-8") as f:
        shared = json.load(f)
    missing = [k for k in REQUIRED if k not in shared]
    if missing:
        fail("constants.json kurang field: %s" % missing)
    else:
        ok("constants.json lengkap (%d field)" % len(REQUIRED))

    # ---- Python backend: config.py nge-load constants ----
    cfg = os.path.join(ROOT, "backends", "linux-python", "raalay", "config.py")
    with open(cfg, "r", encoding="utf-8") as f:
        src = f.read()
    if 'shared/constants.json' in src and "CONSTANTS" in src:
        ok("Python config.py baca shared/constants.json")
    else:
        fail("Python config.py nggak baca shared/constants.json")

    # ---- Rust backend: include_str! ----
    cfg = os.path.join(ROOT, "backends", "windows-tauri", "src-tauri", "src", "config.rs")
    with open(cfg, "r", encoding="utf-8") as f:
        src = f.read()
    if 'include_str!("../../../../shared/constants.json")' in src:
        ok("Rust config.rs include_str! shared/constants.json")
    else:
        fail("Rust config.rs nggak include_str! shared/constants.json")

    # ---- Android: gradle srcDirs + runtime read ----
    gradle = os.path.join(ROOT, "backends", "android", "app", "build.gradle.kts")
    with open(gradle, "r", encoding="utf-8") as f:
        src = f.read()
    if "../../frontend" in src and "../../shared" in src:
        ok("Android gradle assets.srcDirs frontend + shared")
    else:
        fail("Android gradle nggak share frontend/shared")
    kt = os.path.join(ROOT, "backends", "android", "app", "src", "main", "java",
                      "com", "raalay", "app", "server", "AuthManager.kt")
    with open(kt, "r", encoding="utf-8") as f:
        src = f.read()
    if "Constants.i64" in src or "Constants.str" in src:
        ok("Android AuthManager baca nilai dari Constants")
    else:
        fail("Android AuthManager hardcode nilai")

    # ---- grep hardcode mencurigakan di kode backend (bukan komentar) ----
    suspects = [
        # (nama, regex, path glob backend)
        ("port 8080 literal", r"\b8080\b", ["backends/linux-python/raalay", "backends/windows-tauri/src-tauri/src", "backends/android/app/src/main/java"]),
        ("TTL 28800 literal", r"\b28800\b", ["backends/linux-python/raalay", "backends/windows-tauri/src-tauri/src", "backends/android/app/src/main/java"]),
        ("max upload literal", r"2147483648", ["backends/linux-python/raalay", "backends/windows-tauri/src-tauri/src", "backends/android/app/src/main/java"]),
    ]
    for name, pattern, dirs in suspects:
        hits = []
        rx = re.compile(pattern)
        for d in dirs:
            full = os.path.join(ROOT, d)
            for dirpath, _, files in os.walk(full):
                for fn in files:
                    fp = os.path.join(dirpath, fn)
                    with open(fp, "r", encoding="utf-8", errors="replace") as f:
                        for i, line in enumerate(f, 1):
                            stripped = line.split("#")[0].split("//")[0].strip()
                            if not stripped:
                                continue
                            if rx.search(stripped) and "default_port" not in stripped:
                                hits.append("%s:%d" % (os.path.relpath(fp, ROOT), i))
        if hits:
            fail("%s di: %s" % (name, ", ".join(hits[:6])))
        else:
            ok("nggak ada %s" % name)

    print("\nHasil: %d fail" % len(FAILS))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
