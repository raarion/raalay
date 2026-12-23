# Testing — RaaLay

Cara ngetes kontrak & backend. Refer: `api-contract.md §7` (checklist
implementasi backend).

## Tingkatan test

1. **Contract test pytest** (`tests/contract/`) — sumber kebenaran utama.
   Jalur HTTP murni, jalan di backend MANAPUN yang implementasi kontrak.
2. **Smoke CLI** (`scripts/verify-contract.py`) — 17 cek cepat, tanpa pytest.
3. **Unit test Rust** (`cargo test`) — logic auth/files non-GUI.
4. **Guard Chromium 53** (`ci-frontend` workflow) — grep pola terlarang.

## Menjalankan contract test

```bash
pip install pytest requests websocket-client

# pilih salah satu target:
(cd backends/linux-python && python3 raalay.py --no-browser --port 8080 --password raalay-test-pass &)
# (cd scripts && python3 dev-mock-server.py --port 8080 --no-browser &)
# (cd backends/windows-tauri/src-tauri && RAALAY_PASSWORD=raalay-test-pass cargo run &)

RAALAY_BASE_URL=http://127.0.0.1:8080 RAALAY_TEST_PASSWORD=raalay-test-pass \
  pytest tests/contract/ -v
```

- `RAALAY_BASE_URL` default `http://127.0.0.1:8080`.
- `RAALAY_TEST_PASSWORD` default `raalay-test-pass`; backend Linux dijalankan
  dengan password yang sama. Mock server terima kredensial apapun.

## Cakupan

| File                  | Isi                                                        |
|-----------------------|------------------------------------------------------------|
| `test_info.py`        | shape `/api/health`, `/api/info`, contract_version match shared, preflight 204 |
| `test_auth.py`        | login, me, logout, token via query, QR flow (generate→exchange→reuse 401), FORBIDDEN |
| `test_files.py`       | listing, dotfile hidden, stat, mkdir (nested), rename, delete (recursive/root guard), path traversal ×8 |
| `test_upload.py`      | multipart 201 shape, conflict/overwrite, name override, nama jahat, download roundtrip, disposition inline, Range 206/416 |
| `test_content.py`     | text roundtrip, `if_modified_since` 200/409, non-UTF-8 → 400, >2 MiB → 413 |
| `test_ws.py`          | ping→pong, token invalid ditolak, broadcast `file.changed` |
| `test_zz_ratelimit.py`| 5 gagal → 401, berikutnya → 429 RATE_LIMITED (sengaja jalan terakhir, suffix `zz`) |

## Fixtures

`tests/fixtures/sample-files/` — contoh file kecil buat tes manual
(config.json, notes.txt, tiny.png).

## Rate limit & isolasi test

Rate limit per-IP (127.0.0.1). Setelah `test_zz_ratelimit`, IP kena limit 60
detik — itu alasan file-nya dijalankan TERAKHIR (urutan alfabetis pytest).
Kalau mau test terisolasi, restart backend atau tunggu window lewat.
