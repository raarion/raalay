# test_info.py — /api/health & /api/info (kontrak §2.1, §2.2, §1.6, §8)
import requests

from conftest import BASE_URL, api


def test_health_shape():
    res = requests.get(BASE_URL + "/api/health", timeout=10)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert isinstance(body["uptime_seconds"], int)


def test_info_shape():
    res = api("GET", "/api/info")
    assert res.status_code == 200
    body = res.json()
    for key in ("app", "version", "platform", "host_name", "host_ip", "port",
                "requires_auth", "auth_methods", "capabilities",
                "transfer_dir_display"):
        assert key in body, "field hilang di /api/info: %s" % key
    assert body["app"] == "RaaLay"
    assert body["platform"] in ("windows", "linux", "android")
    assert isinstance(body["port"], int)
    assert body["requires_auth"] is True
    assert set(body["auth_methods"]) == {"password", "qr"}


def test_info_contract_version_matches_shared():
    # kontrak §8: backend WAJIB ngirim contract_version, harus match shared
    import json
    import os
    shared_path = os.path.join(os.path.dirname(__file__), "..", "..", "shared", "constants.json")
    with open(shared_path, "r", encoding="utf-8") as f:
        shared = json.load(f)
    res = api("GET", "/api/info")
    assert res.json()["contract_version"] == shared["contract_version"]


def test_info_capabilities_keys():
    caps = api("GET", "/api/info").json()["capabilities"]
    for key in ("upload", "download", "edit_text", "preview_text", "preview_image",
                "preview_video", "preview_audio", "preview_pdf", "mkdir",
                "rename", "delete", "qr_pairing", "websocket", "max_upload_bytes"):
        assert key in caps, "capability hilang: %s" % key
    assert caps["max_upload_bytes"] > 0


def test_options_preflight_204():
    # kontrak §5.7 + checklist §7: OPTIONS balikin 204 + header CORS
    res = requests.options(BASE_URL + "/api/files", timeout=10)
    assert res.status_code == 204
    assert res.headers.get("Access-Control-Allow-Origin") == "*"
    assert "DELETE" in res.headers.get("Access-Control-Allow-Methods", "")
    assert "Authorization" in res.headers.get("Access-Control-Allow-Headers", "")


def test_unknown_endpoint_404(guest_token):
    # token valid + endpoint nggak dikenal -> 404 (tanpa token 401 dulu, by design)
    res = api("GET", "/api/nggak-ada", token=guest_token)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"
