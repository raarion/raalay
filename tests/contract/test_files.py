# test_files.py — listing, stat, mkdir, rename, delete, path safety (kontrak §3)
from conftest import api


def test_list_root_shape(guest_token):
    res = api("GET", "/api/files", token=guest_token)
    assert res.status_code == 200
    body = res.json()
    assert body["path"] == ""
    assert isinstance(body["entries"], list)


def test_entry_shape(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("a.txt", b"halo", "text/plain")},
        data={"path": sandbox})
    res = api("GET", "/api/files", token=guest_token, params={"path": sandbox})
    assert res.status_code == 200
    entries = res.json()["entries"]
    assert len(entries) == 1
    e = entries[0]
    assert e["name"] == "a.txt"
    assert e["path"] == sandbox + "/a.txt"
    assert e["type"] == "file"
    assert e["kind"] == "text"
    assert e["size"] == 4
    assert isinstance(e["modified_at"], int)
    assert e["readable"] is True and e["writable"] is True


def test_directory_entry_no_kind(sandbox, guest_token):
    api("POST", "/api/files/mkdir", token=guest_token,
        json={"path": sandbox + "/sub"})
    res = api("GET", "/api/files", token=guest_token, params={"path": sandbox})
    e = [x for x in res.json()["entries"] if x["name"] == "sub"][0]
    assert e["type"] == "directory"
    assert e["size"] is None
    assert "kind" not in e


def test_hidden_dotfiles(sandbox, guest_token):
    # kontrak §3.1: dotfile hidden kecuali include_hidden=true
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": (".rahasia.txt", b"x", "text/plain")},
        data={"path": sandbox})
    res = api("GET", "/api/files", token=guest_token, params={"path": sandbox})
    assert res.json()["entries"] == []
    res = api("GET", "/api/files", token=guest_token,
              params={"path": sandbox, "include_hidden": "true"})
    names = [e["name"] for e in res.json()["entries"]]
    assert ".rahasia.txt" in names


def test_list_missing_dir_404(sandbox, guest_token):
    res = api("GET", "/api/files", token=guest_token, params={"path": sandbox + "/nggak-ada"})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"


def test_stat(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("s.txt", b"12345", "text/plain")}, data={"path": sandbox})
    res = api("GET", "/api/files/stat", token=guest_token,
              params={"path": sandbox + "/s.txt"})
    assert res.status_code == 200
    body = res.json()
    assert body["kind"] == "text"
    assert body["size"] == 5


def test_stat_missing_404(sandbox, guest_token):
    res = api("GET", "/api/files/stat", token=guest_token,
              params={"path": sandbox + "/nggak-ada"})
    assert res.status_code == 404


def test_mkdir_201_shape(sandbox, guest_token):
    res = api("POST", "/api/files/mkdir", token=guest_token,
              json={"path": sandbox + "/folderbaru"})
    assert res.status_code == 201
    body = res.json()
    assert body["path"] == sandbox + "/folderbaru"
    assert "created_at" in body


def test_mkdir_nested(sandbox, guest_token):
    res = api("POST", "/api/files/mkdir", token=guest_token,
              json={"path": sandbox + "/a/b/c"})
    assert res.status_code == 201


def test_mkdir_conflict(sandbox, guest_token):
    api("POST", "/api/files/mkdir", token=guest_token, json={"path": sandbox + "/dua"})
    res = api("POST", "/api/files/mkdir", token=guest_token, json={"path": sandbox + "/dua"})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CONFLICT"


def test_rename(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("lama.txt", b"x", "text/plain")}, data={"path": sandbox})
    res = api("POST", "/api/files/rename", token=guest_token,
              json={"from": sandbox + "/lama.txt", "to": sandbox + "/baru.txt"})
    assert res.status_code == 200
    assert res.json()["from"] == sandbox + "/lama.txt"
    assert res.json()["to"] == sandbox + "/baru.txt"
    res = api("GET", "/api/files/stat", token=guest_token,
              params={"path": sandbox + "/baru.txt"})
    assert res.status_code == 200


def test_rename_source_missing_404(sandbox, guest_token):
    res = api("POST", "/api/files/rename", token=guest_token,
              json={"from": sandbox + "/nggak-ada", "to": sandbox + "/x"})
    assert res.status_code == 404


def test_rename_target_exists_409(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("a.txt", b"a", "text/plain")}, data={"path": sandbox})
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("b.txt", b"b", "text/plain")}, data={"path": sandbox})
    res = api("POST", "/api/files/rename", token=guest_token,
              json={"from": sandbox + "/a.txt", "to": sandbox + "/b.txt"})
    assert res.status_code == 409


def test_delete_file_204(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("del.txt", b"x", "text/plain")}, data={"path": sandbox})
    res = api("DELETE", "/api/files", token=guest_token,
              params={"path": sandbox + "/del.txt"})
    assert res.status_code == 204
    res = api("GET", "/api/files/stat", token=guest_token,
              params={"path": sandbox + "/del.txt"})
    assert res.status_code == 404


def test_delete_empty_dir_requires_recursive(sandbox, guest_token):
    api("POST", "/api/files/mkdir", token=guest_token, json={"path": sandbox + "/kosong"})
    res = api("DELETE", "/api/files", token=guest_token,
              params={"path": sandbox + "/kosong"})
    # kontrak §3.7: 409 atau 400, dua-duanya legal
    assert res.status_code in (400, 409)
    res = api("DELETE", "/api/files", token=guest_token,
              params={"path": sandbox + "/kosong", "recursive": "true"})
    assert res.status_code == 204


def test_delete_nonempty_dir_no_recursive_409(sandbox, guest_token):
    api("POST", "/api/files/upload", token=guest_token,
        files={"file": ("file.txt", b"x", "text/plain")}, data={"path": sandbox})
    res = api("DELETE", "/api/files", token=guest_token, params={"path": sandbox})
    assert res.status_code == 409


def test_delete_missing_404(sandbox, guest_token):
    res = api("DELETE", "/api/files", token=guest_token,
              params={"path": sandbox + "/nggak-ada"})
    assert res.status_code == 404


def test_delete_root_rejected(guest_token):
    # kontrak §3.7: hapus transfer root (path="") -> 400 INVALID_PATH
    res = api("DELETE", "/api/files", token=guest_token, params={"path": ""})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_PATH"


# ---- path traversal (aturan #6: dosa besar; kontrak §3.1, §5.1) ----
def test_traversal_dotdot_listing(guest_token):
    res = api("GET", "/api/files", token=guest_token, params={"path": "../etc/passwd"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_PATH"


def test_traversal_inner_dotdot(guest_token, sandbox):
    res = api("GET", "/api/files", token=guest_token,
              params={"path": sandbox + "/../../etc"})
    assert res.status_code == 400


def test_traversal_leading_slash(guest_token):
    res = api("GET", "/api/files", token=guest_token, params={"path": "/etc/passwd"})
    assert res.status_code == 400


def test_traversal_backslash(guest_token):
    res = api("GET", "/api/files", token=guest_token, params={"path": "..\\windows\\system32"})
    assert res.status_code == 400


def test_traversal_download(guest_token):
    res = api("GET", "/api/files/download", token=guest_token,
              params={"path": "../etc/passwd"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_PATH"


def test_traversal_upload_field(sandbox, guest_token):
    res = api("POST", "/api/files/upload", token=guest_token,
              files={"file": ("../jahat.txt", b"x", "text/plain")},
              data={"path": sandbox})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_PATH"


def test_traversal_rename(guest_token):
    res = api("POST", "/api/files/rename", token=guest_token,
              json={"from": "../a", "to": "b"})
    assert res.status_code == 400


def test_traversal_mkdir(guest_token):
    res = api("POST", "/api/files/mkdir", token=guest_token, json={"path": "../jahat"})
    assert res.status_code == 400
