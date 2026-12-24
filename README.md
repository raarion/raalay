# RaaLay

**Transfer file LAN tanpa cloud, tanpa akun, tanpa internet.** Satu device
jalanin server kecil; device lain di LAN yang sama buka browser dan langsung
oper-operan file. Nama: pelesetan "relay" — Raa (branding) + Relay.

## Isi repo

| Folder                  | Isi                                                        |
|-------------------------|------------------------------------------------------------|
| `docs/`                 | `api-contract.md` (sumber kebenaran API) + dokumen desain  |
| `frontend/`             | UI tunggal vanilla HTML/CSS/JS (kompatibel Chromium 53)    |
| `backends/linux-python` | Backend Linux — Python 3 stdlib, nol dependency            |
| `backends/windows-tauri`| Backend Windows — Tauri 2 (Rust) + axum                    |
| `backends/android`      | Backend Android — Kotlin + NanoHTTPD, minSdk 24            |
| `shared/`               | `constants.json` — satu-satunya sumber angka keramat       |
| `scripts/`              | dev mock server + tooling                                  |
| `tests/contract/`       | pytest contract test (lulus di ketiga implementasi)        |

Satu frontend, tiga backend, satu kontrak. Frontend di-share ke ketiga
backend lewat mekanisme di docs — bukan copy folder (lihat §3 di
`docs/ideas-concepts-mechanism.md`).

## Quick start

### Linux (host)

```bash
cd backends/linux-python
python3 raalay.py
```

- Server jalan di `http://0.0.0.0:8080` (kepakai → cari kosong berikutnya di
  8080–8180, kontrak §1.1).
- Terminal nge-print **password guest** (acak 8 karakter) + URL UI host.
- Browser kebuka otomatis (auto-login host via `?host_token=...`).
- Guest di LAN buka `http://<ip-host>:8080/`, login pakai password atau
  kode QR dari Setelan → Pairing QR.

Opsi: `--port 9000 --dir ~/transfer --password rahasia --no-browser`.
Install permanen: `./install.sh` (copy ke `~/.local/share/raalay` + launcher).

### Windows (host)

```powershell
cd backends/windows-tauri/src-tauri
cargo tauri dev        # butuh Rust + WebView2 (ada di Windows 10/11)
```

Window Tauri terbuka → UI host sama persis dengan Linux. Build installer:
`cargo tauri build` → `.msi`/`.exe`.

Di Linux, crate ini jalan **headless** (server aja, tanpa UI) — berguna buat
test: `cargo run` dengan env `RAALAY_DIR`, `RAALAY_FRONTEND`,
`RAALAY_PASSWORD`.

### Android (host)

```bash
cd backends/android
./gradlew assembleDebug
adb install app/build/outputs/apk/debug/app-debug.apk
```

- APK ~1 MB (debug, tanpa shrink). Server NanoHTTPD jalan sebagai foreground service (notifikasi
  persistent, tetap hidup saat layar mati).
- Transfer root: app-private storage (`getExternalFilesDir`).
- Guest nyambung ke `http://<ip-android>:8080/` di Wi-Fi/hotspot yang sama.

### Guest (perangkat manapun)

1. Buka browser ke `http://<ip-host>:<port>/`.
2. Login: password, atau tukar kode QR yang host tampilkan.
3. Browse, preview (teks bisa diedit in-place), upload dengan progress bar,
   download, rename, mkdir, delete.

## Dev: mock server

Nggak mau jalanin backend beneran? Mock server implementasi kontrak penuh
dengan data dummy in-memory:

```bash
python3 scripts/dev-mock-server.py
# buka http://127.0.0.1:8080/
# login: username apapun (pakai 'host' buat role host) + password apapun
```

## Test

```bash
pip install pytest requests websocket-client

# backend Linux jalan dulu:
(cd backends/linux-python && python3 raalay.py --no-browser --password raalay-test-pass &)

# contract test (65 test):
RAALAY_BASE_URL=http://127.0.0.1:8080 RAALAY_TEST_PASSWORD=raalay-test-pass \
  pytest tests/contract/ -v
```

Sama suite ini lulus di ketiga implementasi:
Linux Python (65/65), Rust axum via binary headless (65/65), mock server
(65/65). Smoke test cepat tanpa pytest:

```bash
python3 scripts/verify-contract.py http://127.0.0.1:8080
```

Cek konsistensi konstanta (no hardcode):

```bash
python3 scripts/sync-constants.py
```

## Keamanan (ringkas)

- Semua endpoint (kecuali health/info/login/qr) wajib token session
  (`Authorization: Bearer` atau `?token=` untuk download/preview).
- Token ≥ 32 byte CSPRNG, TTL 8 jam (guest) / 24 jam (host), mati saat server
  restart atau logout.
- Rate limit login 5 gagal / 60 detik / IP → `429 RATE_LIMITED`.
- QR pairing single-use, kadaluarsa 10 menit, prefix `RL-`.
- Path traversal ditolak di ketiga backend (realpath prefix check;
  test wajib lulus sebelum lanjut).
- v1 HTTP-only (model kepercayaan LAN) — jangan pakai di jaringan musuh.
- Token & password nggak pernah masuk log.

## Constraint frontend

UI wajib jalan di Android 7 System WebView (Chromium 53): tanpa
`async/await`, `?.`, `??`, ES modules, flexbox `gap`, `prefers-color-scheme`.
Pakai IIFE namespace `window.RL`, fetch untuk endpoint, XHR untuk upload
(progress). Cek `docs/api-contract.md §6` sebelum nyentuh frontend.

## CI

`.github/workflows/`: `ci-frontend` (guard Chromium 53), `ci-linux-python`,
`ci-contract` (suite penuh vs Python + Rust headless + mock),
`ci-windows-tauri` (cargo check/test full), `ci-android` (assembleDebug +
cek isi APK), `release` (msi/exe + zip + apk per tag `v*`).

## Pasang di Linux (satu perintah)

```bash
curl -fsSL https://raw.githubusercontent.com/raarion/raalay/main/get.sh | bash
```

Perbarui dengan perintah yang sama. Hapus dengan `bash backends/linux-python/uninstall.sh` (folder `~/RaaLay` tidak dihapus).
