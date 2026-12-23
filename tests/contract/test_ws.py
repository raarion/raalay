# test_ws.py — WebSocket ping/pong + auth (kontrak §4)
import json

import pytest
import websocket

from conftest import BASE_URL, guest_token, api  # noqa: F401


def ws_url(token):
    return BASE_URL.replace("http://", "ws://") + "/ws?token=" + token


def test_ws_ping_pong(guest_token):
    ws = websocket.create_connection(ws_url(guest_token), timeout=5)
    ws.send(json.dumps({"action": "ping"}))
    msg = json.loads(ws.recv())
    assert msg == {"event": "pong"}
    ws.close()


def test_ws_invalid_token_rejected():
    # kontrak §4.3: token invalid -> server nolak (HTTP 401 sebelum upgrade)
    with pytest.raises(Exception):
        websocket.create_connection(ws_url("token-palsu-total"), timeout=5)


def test_ws_file_changed_event(sandbox, guest_token):
    # mutasi lewat HTTP harus ngasilin event file.changed ke client WS
    import time
    ws = websocket.create_connection(ws_url(guest_token), timeout=5)
    time.sleep(0.2)
    res = api("POST", "/api/files/mkdir", token=guest_token,
              json={"path": sandbox + "/wsdir"})
    assert res.status_code == 201
    msg = json.loads(ws.recv())
    assert msg["event"] == "file.changed"
    assert msg["data"]["path"] == sandbox + "/wsdir"
    assert msg["data"]["action"] == "created"
    ws.close()
