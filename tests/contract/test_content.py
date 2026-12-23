# test_content.py — GET/PUT text content (kontrak §3.5, §3.6)
from conftest import api

TWO_MIB = 2 * 1024 * 1024


def test_content_roundtrip(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("n.txt", b"Halo\nDunia", "text/plain")}, data={"path": sandbox})
    p = sandbox + "/n.txt"
    res = api("GET", "/api/files/content", token=guest_token, params={"path": p})
    assert res.status_code == 200
    body = res.json()
    assert body["path"] == p
    assert body["content"] == "Halo\nDunia"
    assert body["encoding"] == "utf-8"
    assert body["size"] == 10
    assert "modified_at" in body

    res = api("PUT", "/api/files/content", token=guest_token,
              json={"path": p, "content": "Konten baru di sini", "encoding": "utf-8"})
    assert res.status_code == 200
    body = res.json()
    assert body["size"] == 19  # "Konten baru di sini" = 19 byte UTF-8
    assert "modified_at" in body

    res = api("GET", "/api/files/content", token=guest_token, params={"path": p})
    assert res.json()["content"] == "Konten baru di sini"


def test_content_if_modified_since_ok(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("m.txt", b"x", "text/plain")}, data={"path": sandbox})
    p = sandbox + "/m.txt"
    mtime = api("GET", "/api/files/content", token=guest_token, params={"path": p}).json()["modified_at"]
    res = api("PUT", "/api/files/content", token=guest_token,
              json={"path": p, "content": "y", "if_modified_since": mtime})
    assert res.status_code == 200


def test_content_if_modified_since_conflict(sandbox, guest_token):
    # optimistic concurrency: mtime beda -> 409 (kontrak §3.6)
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("c.txt", b"x", "text/plain")}, data={"path": sandbox})
    p = sandbox + "/c.txt"
    res = api("PUT", "/api/files/content", token=guest_token,
              json={"path": p, "content": "y", "if_modified_since": 1})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CONFLICT"


def test_content_non_utf8_rejected(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("bin.dat", b"\xff\xfe\x00\x01binary", "application/octet-stream")},
        data={"path": sandbox})
    res = api("GET", "/api/files/content", token=guest_token,
              params={"path": sandbox + "/bin.dat"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_BODY"


def test_content_over_2mib_rejected(sandbox, guest_token):
    big = b"a" * (TWO_MIB + 1)
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("gede.txt", big, "text/plain")}, data={"path": sandbox})
    res = api("GET", "/api/files/content", token=guest_token,
              params={"path": sandbox + "/gede.txt"})
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "TOO_LARGE"


def test_put_content_over_2mib_rejected(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("ok.txt", b"x", "text/plain")}, data={"path": sandbox})
    res = api("PUT", "/api/files/content", token=guest_token,
              json={"path": sandbox + "/ok.txt", "content": "a" * (TWO_MIB + 1)})
    assert res.status_code == 413


def test_put_missing_file_404(sandbox, guest_token):
    res = api("PUT", "/api/files/content", token=guest_token,
              json={"path": sandbox + "/nggak-ada.txt", "content": "x"})
    assert res.status_code == 404


def test_put_broken_json_400(sandbox, guest_token):
    res = api("PUT", "/api/files/content", token=guest_token,
              data="{path rusak", headers={"Content-Type": "application/json"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_BODY"
