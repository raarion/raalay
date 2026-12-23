# conftest.py — fixture bersama buat contract test (jalur HTTP murni)
import os
import uuid

import pytest
import requests

# Base URL backend yang lagi jalan. Default 8080 (kontrak §1.1).
BASE_URL = os.environ.get("RAALAY_BASE_URL", "http://127.0.0.1:8080").rstrip("/")

# Password buat login. Backend Linux dijalankan dgn password yang sama:
#   python3 raalay.py --password raalay-test-pass
# Mock server terima kredensial apapun.
TEST_PASSWORD = os.environ.get("RAALAY_TEST_PASSWORD", "raalay-test-pass")


def api(method, path, token=None, **kwargs):
    """Request helper: header Bearer + error envelope langsung jadi dict."""
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = "Bearer " + token
    return requests.request(method, BASE_URL + path, headers=headers, timeout=60, **kwargs)


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session")
def host_token():
    """Token role host. Backend nyata: login loopback -> host (kontrak §2.3).
    Mock: username 'host' -> role host."""
    res = api("POST", "/api/auth/login",
              json={"username": "host", "password": TEST_PASSWORD})
    assert res.status_code == 200, "login host gagal: %s" % res.text
    body = res.json()
    assert body["role"] == "host"
    return body["token"]


@pytest.fixture(scope="session")
def guest_token():
    """Token role guest (login dari loopback tapi username guest-test)."""
    res = api("POST", "/api/auth/login",
              json={"username": "guest-test", "password": TEST_PASSWORD})
    assert res.status_code == 200
    body = res.json()
    assert body["role"] in ("host", "guest")
    # backend nyata: dari loopback -> host. Cukup pastikan token valid.
    return body["token"]


@pytest.fixture()
def sandbox(guest_token):
    """Folder kerja per-test + cleanup otomatis."""
    rel = "test-sbx-" + uuid.uuid4().hex[:8]
    res = api("POST", "/api/files/mkdir", token=guest_token, json={"path": rel})
    assert res.status_code == 201, "mkdir sandbox gagal: %s" % res.text
    yield rel
    api("DELETE", "/api/files", token=guest_token,
        params={"path": rel, "recursive": "true"})
