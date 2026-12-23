# Contract Test — RaaLay

pytest suite buat kontrak `docs/api-contract.md`. 65 test, jalan di ketiga
backend (Linux Python, Rust axum headless, mock server) — cara pakai lihat
`docs/testing.md`.

Aturan penulisan test:

- Jalur HTTP murni via `requests` + `websocket-client` (tanpa import kode backend).
- Sandboxing: fixture `sandbox` bikin folder unik per-test + cleanup otomatis.
- Assersi status code + `error.code` envelope persis kontrak §1.4.
- `test_zz_ratelimit.py` sengaja di-naming `zz` biar dijalankan terakhir.
