#!/usr/bin/env python3
"""verify-contract.py — CLI smoke test cepat kontrak RaaLay (bukan pengganti pytest).

Usage: python3 scripts/verify-contract.py [BASE_URL]
Contoh: python3 scripts/verify-contract.py http://127.0.0.1:8080

Cek ringkas: health, info shape + contract_version, login, list, traversal,
upload/download roundtrip, edit teks, delete, mkdir, rename, preflight CORS.
Password diambil dari env RAALAY_TEST_PASSWORD (default "raalay-test-pass";
mock server terima kredensial apapun).
"""
import io
import json
import os
import sys
import urllib.request
import urllib.error
import uuid

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("RAALAY_BASE_URL", "http://127.0.0.1:8080")).rstrip("/")
PASSWORD = os.environ.get("RAALAY_TEST_PASSWORD", "raalay-test-pass")

PASS = 0
FAIL = 0


def req(method, path, token=None, data=None, raw_body=None, headers=None, form=None):
    url = BASE + path
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = "Bearer " + token
    body = raw_body
    if form is not None:
        boundary = uuid.uuid4().hex
        hdrs["Content-Type"] = "multipart/form-data; boundary=" + boundary
        out = io.BytesIO()
        for name, value in form.get("fields", []):
            out.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, name, value)).encode())
        f = form["file"]
        out.write(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, f[0])).encode())
        out.write(f[1])
        out.write(("\r\n--%s--\r\n" % boundary).encode())
        body = out.getvalue()
    elif data is not None:
        hdrs["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    r = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, detail))


def main():
    print("RaaLay verify-contract @ %s" % BASE)

    # 1. health
    status, body = req("GET", "/api/health")
    check("health 200 + ok", status == 200 and json.loads(body)["ok"] is True)

    # 2. info + contract_version match shared
    status, body = req("GET", "/api/info")
    info = json.loads(body)
    with open(os.path.join(os.path.dirname(__file__), "..", "shared", "constants.json")) as f:
        shared = json.load(f)
    check("info 200 + shape", status == 200 and info.get("app") == "RaaLay")
    check("contract_version match shared", info.get("contract_version") == shared["contract_version"])
    check("capabilities ada", "capabilities" in info and info["capabilities"]["max_upload_bytes"] > 0)

    # 3. preflight
    status, _ = req("OPTIONS", "/api/files")
    check("preflight OPTIONS 204", status == 204)

    # 4. login + me
    status, body = req("POST", "/api/auth/login", data={"username": "verify", "password": PASSWORD})
    check("login 200", status == 200)
    token = json.loads(body)["token"]
    status, body = req("GET", "/api/auth/me", token=token)
    check("me 200", status == 200)

    # 5. traversal
    status, body = req("GET", "/api/files?path=../etc/passwd", token=token)
    check("traversal -> 400 INVALID_PATH", status == 400 and json.loads(body)["error"]["code"] == "INVALID_PATH")

    # 6. upload -> download roundtrip
    payload = b"verify-contract-" + os.urandom(16)
    status, body = req("POST", "/api/files/upload", token=token,
                       form={"fields": [("path", "")], "file": ("verify.bin", payload)})
    check("upload 201", status == 201)
    status, body = req("GET", "/api/files/download?path=verify.bin", token=token)
    check("download roundtrip", status == 200 and body == payload)

    # 7. text edit roundtrip
    status, body = req("POST", "/api/files/upload", token=token,
                       form={"fields": [("path", "")], "file": ("verify.txt", (b"halo"))})
    status, body = req("GET", "/api/files/content?path=verify.txt", token=token)
    check("GET content 200", status == 200)
    mtime = json.loads(body)["modified_at"]
    status, body = req("PUT", "/api/files/content", token=token,
                       data={"path": "verify.txt", "content": "diedit", "encoding": "utf-8"})
    check("PUT content 200", status == 200)
    status, body = req("GET", "/api/files/content?path=verify.txt", token=token)
    check("PUT roundtrip", json.loads(body)["content"] == "diedit")

    # 8. mkdir + rename + delete
    sandbox = "verify-" + uuid.uuid4().hex[:6]
    status, body = req("POST", "/api/files/mkdir", token=token, data={"path": sandbox})
    check("mkdir 201", status == 201)
    status, body = req("POST", "/api/files/rename", token=token,
                       data={"from": "verify.txt", "to": sandbox + "/verify.txt"})
    check("rename 200", status == 200)
    status, body = req("DELETE", "/api/files?path=" + sandbox + "&recursive=true", token=token)
    check("delete recursive 204", status == 204)
    req("DELETE", "/api/files?path=verify.bin", token=token)
    req("DELETE", "/api/files?path=verify.txt", token=token)

    # 9. logout
    status, _ = req("POST", "/api/auth/logout", token=token)
    check("logout 204", status == 204)

    print("\nHasil: %d pass, %d fail" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
