
# RaaLay — Backend Windows (Tauri 2 + axum)

Implementasi kontrak `docs/api-contract.md` di Windows pakai Tauri 2 (UI host
WebView2) + axum (server LAN).

## Struktur

- `src-tauri/src/main.rs` — entry: axum jalan dulu (0.0.0.0:8080-8180), host
  token di-issue, window Tauri dibuka ke `http://127.0.0.1:<port>/?host_token=...`
  (pola auto-login sama kayak Linux, docs ideas §3.2).
- `src-tauri/src/{server,api,auth,files,ws,config}.rs` — paralel dari backend Python.
- `tauri.conf.json` — `frontendDist: "../../../frontend"` (frontend bareng,
  nggak di-copy).

## Dev di Windows

```powershell
cd backends/windows-tauri/src-tauri
cargo tauri dev
```

## Dev di Linux (headless, buat test)

Tauri UI cuma target Windows (WebView2). Di Linux crate yang sama jalan
headless — server axum aja, logic non-GUI identik:

```bash
cargo check            # syntax semua modul
cargo test             # unit test auth/files (non-GUI)
cargo run              # headless server; RAALAY_DIR/RAALAY_FRONTEND/RAALAY_PASSWORD (env)
```

UI host juga bisa dibuka dari browser biasa di alamat yang ke-print.

## Catatan CORS

`tower-http` dicantumin sesuai spesifikasi, tapi preflight dijawab manual
(204) lewat middleware di `server.rs` karena kontrak §5.7 minta 204 sedangkan
`CorsLayer` tower-http balikin 200.
