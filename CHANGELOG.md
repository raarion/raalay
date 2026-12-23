# Changelog

Format ngikutin [Keep a Changelog](https://keepachangelog.com/id/1.1.0/)
dan versi di sini match `shared/constants.json` + kontrak (api-contract.md §8).

## [1.0.0] - 2026-12-23

Versi awal, kontrak `1.0` (stabil).

### Ditambahin

- **Kontrak API v1.0** (`docs/api-contract.md`): auth (password + QR
  single-use), file ops (list/download/upload/content/mkdir/rename/delete/
  stat), WebSocket ping/pong + event `file.changed`, error envelope standar
  §1.4, rate limit 5/60s, CORS preflight 204.
- **Frontend tunggal** vanilla HTML/CSS/JS kompatibel Chromium 53 (Android 7):
  login password+QR tab, file browser (breadcrumb, upload progress via XHR,
  download, rename, mkdir, delete), preview (teks editable in-place, image/
  video/audio inline, pdf iframe, other → download), setelan (tema manual,
  info server, QR pairing host), WebSocket reconnect backoff.
- **Backend Linux** — Python 3 stdlib (`ThreadingHTTPServer`), streaming
  multipart (upload 100 MB+ tanpa makan RAM), dukungan Range 206/416 buat
  seek video, path safety realpath prefix check, auto-login host via temp
  file 0600, `install.sh` + entry `.desktop`.
- **Backend Windows** — Tauri 2 + axum 0.7: paralel penuh dari backend
  Linux, window host ke `?host_token=`; di Linux crate jalan headless buat
  test (semua logic non-GUI dites, 8 unit test + 65 contract test lulus).
- **Backend Android** — Kotlin + NanoHTTPD/NanoWSD, minSdk 24: frontend
  dilayani dari `assets` (shared via gradle `srcDirs`, bukan copy), transfer
  root app-private, foreground service `dataSync` dgn notifikasi persistent,
  WebView Chromium-53-ready.
- **Tooling**: `scripts/dev-mock-server.py` (kontrak penuh dgn data dummy
  in-memory), `scripts/verify-contract.py` (smoke test 17 cek),
  `scripts/sync-constants.py` (anti-hardcode), contract test pytest
  (65 test, lulus di ketiga implementasi), 6 workflow CI/CD.
