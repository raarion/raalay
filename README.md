<p align="center">
  <img src="docs/assets/raalay.svg" width="96" alt="Logo RaaLay">
</p>
<h1 align="center">RaaLay</h1>
<p align="center"><b>Dari sini ke situ, tanpa lewat internet.</b><br>
Oper file antara HP dan komputer lewat Wi-Fi sendiri. Tanpa akun, tanpa awan.</p>

<p align="center">
  <a href="https://github.com/raarion/raalay/releases/download/apk-latest/raalay-debug.apk"><b>⬇ Unduh APK Android</b></a>
  &nbsp;|&nbsp;
  <a href="#pasang-di-linux"><b>Pasang di Linux</b></a>
</p>

<p align="center">
  <img src="docs/assets/app-desktop.png" width="68%" alt="RaaLay di komputer">
  <img src="docs/assets/app-mobile.png" width="22%" alt="RaaLay di HP">
</p>

## Pasang di Linux

```bash
curl -fsSL https://raw.githubusercontent.com/raarion/raalay/main/get.sh | bash
```

Tanpa `sudo`. Butuh `curl` dan Python 3.8+. Perbarui dengan perintah yang sama, lalu jalankan **RaaLay** dari menu aplikasi.
Menghapus: `rm -rf ~/.local/share/raalay ~/.local/bin/raalay ~/.local/share/applications/raalay.desktop` (folder `~/RaaLay` tetap ada).

## Pasang di Android (7.0+)

[Unduh `raalay-debug.apk`](https://github.com/raarion/raalay/releases/download/apk-latest/raalay-debug.apk), buka filenya, lalu izinkan pemasangan dari sumber tidak dikenal.

> **Jujur saja:** ini masih APK debug untuk pemakaian pribadi. Saat memperbarui, Anda mungkin harus uninstall versi lama, dan file di dalam aplikasi ikut terhapus.

## Kenapa RaaLay

- Tamu tidak perlu memasang apa pun, cukup browser.
- File tidak pernah keluar dari jaringan lokal Anda.
- Login dengan password atau kode QR sekali pakai.
- Unggah, unduh, pratinjau, ganti nama, dan buat folder dari satu halaman.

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
