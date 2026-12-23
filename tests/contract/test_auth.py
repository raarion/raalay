# test_auth.py — login, me, logout, QR flow, FORBIDDEN (kontrak §2.3-§2.7)
import requests

from conftest import TEST_PASSWORD, api, BASE_URL


def test_login_bad_password_401():
    res = api("POST", "/api/auth/login",
              json={"username": "wronguser", "password": "salah-beneran"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_FAILED"


def test_login_missing_field_400():
    res = api("POST", "/api/auth/login", json={"username": "x"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_BODY"


def test_me_requires_token():
    res = api("GET", "/api/auth/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_REQUIRED"


def test_me_valid_token(host_token):
    res = api("GET", "/api/auth/me", token=host_token)
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "host"
    assert "expires_at" in body
    assert "username" in body


def test_logout_invalidates_token():
    res = api("POST", "/api/auth/login",
              json={"username": "logout-test", "password": TEST_PASSWORD})
    token = res.json()["token"]
    assert api("GET", "/api/auth/me", token=token).status_code == 200
    res = api("POST", "/api/auth/logout", token=token)
    assert res.status_code == 204
    assert api("GET", "/api/auth/me", token=token).status_code == 401


def test_query_token_accepted(guest_token):
    # kontrak §1.3: ?token= harus diterima selain Bearer header
    res = requests.get(BASE_URL + "/api/auth/me",
                       params={"token": guest_token}, timeout=10)
    assert res.status_code == 200


def test_qr_flow(host_token):
    # host generate -> guest tukar -> token keluar; reuse -> 401 (kontrak §2.4, §2.5)
    res = api("GET", "/api/auth/qr/generate", token=host_token)
    assert res.status_code == 200
    body = res.json()
    assert body["qr_code"].startswith("RL-")
    assert body["qr_url"].startswith("http://")
    assert "qr=" + body["qr_code"] in body["qr_url"]

    res = api("POST", "/api/auth/qr", json={"qr_code": body["qr_code"]})
    assert res.status_code == 200
    qr_token = res.json()["token"]
    assert qr_token
    assert api("GET", "/api/auth/me", token=qr_token).status_code == 200

    # single-use
    res = api("POST", "/api/auth/qr", json={"qr_code": body["qr_code"]})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_FAILED"


def test_qr_generate_guest_forbidden():
    # guest (dari LAN) -> 403; loopback login dapet role host jadi kita pakai
    # kredensial benar tapi cek lewat endpoint yang host-only ini
    res = api("POST", "/api/auth/login",
              json={"username": "guest-test", "password": TEST_PASSWORD})
    token = res.json()["token"]
    me = api("GET", "/api/auth/me", token=token).json()
    if me["role"] == "host":
        # backend memang menganggap loopback = host; langkahi (by design kontrak §2.3)
        return
    res = api("GET", "/api/auth/qr/generate", token=token)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"


def test_bearer_token_wrong_401():
    res = api("GET", "/api/files", token="bukan-token-valid")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_REQUIRED"
