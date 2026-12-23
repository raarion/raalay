# test_upload.py — multipart upload (kontrak §3.4)
from conftest import api


def test_upload_201_shape(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("catatan.txt", b"isi file", "text/plain")},
              data={"path": sandbox})
    assert res.status_code == 201
    body = res.json()
    assert body["path"] == sandbox + "/catatan.txt"
    assert body["name"] == "catatan.txt"
    assert body["size"] == 8
    assert "modified_at" in body


def test_upload_default_root(sandbox, guest_token):
    # path kosong -> root
    name = "root-" + sandbox + ".txt"
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": (name, b"x", "text/plain")}, data={"path": ""})
    assert res.status_code == 201
    assert res.json()["path"] == name
    api("DELETE", "/api/files", token=guest_token, params={"path": name})


def test_upload_conflict_then_overwrite(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("dup.txt", b"pertama", "text/plain")}, data={"path": sandbox})
    assert res.status_code == 201
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("dup.txt", b"kedua", "text/plain")}, data={"path": sandbox})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CONFLICT"
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("dup.txt", b"kedua", "text/plain")},
              data={"path": sandbox, "overwrite": "true"})
    assert res.status_code == 201
    # isi keganti
    res = api("GET", "/api/files/content", token=guest_token,
              params={"path": sandbox + "/dup.txt"})
    assert res.json()["content"] == "kedua"


def test_upload_name_override(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("asli.txt", b"data", "text/plain")},
              data={"path": sandbox, "name": "ganti-nama.txt"})
    assert res.status_code == 201
    assert res.json()["path"] == sandbox + "/ganti-nama.txt"


def test_upload_bad_name_rejected(sandbox, guest_token):
    # docs ideas §5.1: nama dengan /, \, .., kontrol -> nolak
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("sub/jahat.txt", b"x", "text/plain")}, data={"path": sandbox})
    assert res.status_code == 400


def test_upload_missing_file_part_400(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token, data={"path": sandbox})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_BODY"


def test_upload_binary_and_kind(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("gambar.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, "image/png")},
              data={"path": sandbox})
    assert res.status_code == 201
    res = api("GET", "/api/files/stat", token=guest_token,
              params={"path": sandbox + "/gambar.png"})
    assert res.json()["kind"] == "image"


def test_download_roundtrip(sandbox, guest_token):
    payload = bytes(range(256)) * 64  # 16 KB binari
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("bin.dat", payload, "application/octet-stream")},
        data={"path": sandbox})
    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": sandbox + "/bin.dat"})
    assert res.status_code == 200
    assert res.content == payload
    assert res.headers["Content-Disposition"].startswith("attachment")
    assert res.headers.get("Accept-Ranges") == "bytes"


def test_download_disposition_inline(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("x.png", b"\x89PNG", "image/png")}, data={"path": sandbox})
    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": sandbox + "/x.png", "inline": "1"})
    assert res.headers["Content-Disposition"].startswith("inline")


def test_download_missing_404(sandbox, guest_token):
    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": sandbox + "/nggak-ada"})
    assert res.status_code == 404


def test_download_directory_404(sandbox, guest_token):
    res = api("GET", "/api/files/download", token=guest_token, params={"path": sandbox})
    assert res.status_code == 404


def test_range_support(sandbox, guest_token):
    # kontrak §3.3: 206 + Content-Range, suffix range, 416
    payload = bytes(range(256)) * 4  # 1024 byte
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("rng.bin", payload, "application/octet-stream")},
        data={"path": sandbox})
    p = sandbox + "/rng.bin"

    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": p}, headers={"Range": "bytes=100-199"})
    assert res.status_code == 206
    assert res.content == payload[100:200]
    assert res.headers["Content-Range"] == "bytes 100-199/1024"

    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": p}, headers={"Range": "bytes=1000-"})
    assert res.status_code == 206
    assert res.content == payload[1000:]

    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": p}, headers={"Range": "bytes=-100"})
    assert res.status_code == 206
    assert res.content == payload[-100:]

    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": p}, headers={"Range": "bytes=99999-"})
    assert res.status_code == 416
