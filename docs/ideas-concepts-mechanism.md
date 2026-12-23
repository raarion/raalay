# Ide, Konsep & Mekanisme — RaaLay

Dokumen ini jelasin APA itu RaaLay, GIMANA cara kerjanya, dan KENAPA
desainnya kayak gini. Ini pendamping konseptual buat `api-contract.md`.

Soal nama: **RaaLay** itu pelesetan dari "relay" — oper-operan file.
Digabung dari "Raa" (branding-ku) + "Relay". Simpel, gampang diinget,
dan langsung kebayang fungsinya.

---

## 1. Visi

RaaLay itu **tool transfer file lokal tanpa cloud, tanpa akun, tanpa
butuh internet**. Satu device jalanin server kecil; device lain di LAN
yang sama buka browser (atau app) dan langsung transfer file.

Goal desain, urut prioritas:

1. **Jalan tanpa internet** — cuma LAN, nggak ada dependensi eksternal
   waktu runtime.
2. **Ringan** — binary/package kecil, memori rendah, startup cepat.
3. **Kerasa native di tiap OS** — bukan "satu framework yang keliatan
   sama di mana-mana", tapi "tiap OS dapet runtime yang paling pas".
4. **Satu source frontend** — kode UI/UX ditulis sekali, deploy ke mana-mana.
5. **Minimum Android 7** — wajib jalan di WebView Chromium 53.
6. **Nggak ada integrasi clipboard** — sengaja di luar scope (v1).

Non-goal: cloud sync, transfer lintas internet, akun antar device,
enkripsi at-rest, multi-user concurrency di luar host+guest.

---

## 2. Konsep inti

### 2.1 Host dan Guest

Setiap sesi transfer punya tepat satu **Host** dan satu atau lebih **Guest**.

| Peran  | Apa itu                                                          |
|--------|------------------------------------------------------------------|
| Host   | Device yang jalanin server. Punya transfer folder.               |
| Guest  | Device apa aja yang nyambung lewat browser atau app ke Host.     |

Satu device bisa jadi Host di satu sesi dan Guest di sesi lain di waktu
beda, tapi dalam satu sesi cuma punya satu peran.

Host dikenali dari `role: "host"` di token-nya. Token Host didapet dari
localhost login (atau auto-login di dalam app host). Guest dapet
`role: "guest"`.

Bedanya:
- Host bisa generate QR code (`/api/auth/qr/generate`).
- Host bisa ubah setting server (port, direktori transfer).
- Guest cuma punya akses level file.

### 2.2 Folder transfer

Host nunjuk SATU direktori sebagai **transfer root**
(default `~/RaaLay`, bisa diatur waktu startup).

- Semua operasi file relatif ke root ini.
- Nggak ada apapun di luar root yang bisa diakses, apapun input path-nya.
- Root dibikin otomatis waktu launch pertama kalau belum ada.
- Path tampilan root di UI (`~/RaaLay`), bukan path OS absolut, biar
  nggak bocorin username OS di QR code yang dibagi-bagi.

### 2.3 Pairing

Dua metode pairing:

**A. Username + password**
- Host punya username/password yang dikonfigurasi (default: `guest` /
  password acak 8 karakter yang ditampilin di UI host waktu first run).
- Guest masukin di layar login.
- Dipakai kalau guest itu manusia di depan browser dan bisa ngetik.

**B. QR code**
- Host generate QR code sekali pakai yang valid 10 menit.
- QR encode `http://<ip-host>:<port>/?qr=<kode>`.
- Guest scan QR → buka URL → frontend baca `?qr=` → POST ke
  `/api/auth/qr` → dapet token.
- Dipakai kalau guest punya kamera dan host bisa nunjukin layar.
- Di HTTP LAN, akses kamera butuh `getUserMedia` yang diblokir
  browser → guest harus pakai app QR scanner eksternal buat buka
  URL-nya, atau ngetik URL-nya manual. (Isi QR pendek; ngetik manual
  masih viable.)
- Di HTTPS (self-signed), QR scan lewat kamera jalan di browser, tapi
  kita nggak wajibin HTTPS di v1. Input manual tetap jalur yang
  dijamin.

**Kenapa dua-duanya?** QR lebih cepet kalau jalan; password lebih
andal kalau QR nggak jalan (host headless, nggak ada kamera, device
enterprise).

### 2.4 Model sesi

- Login balikin token + `expires_at`.
- TTL token: 8 jam (guest), 24 jam (host).
- Token stateless dari sisi guest (disimpen di `sessionStorage` frontend)
  tapi stateful di backend buat revocation (logout, shutdown server).
- Backend nyimpen token store in-memory. Restart → semua token invalid.
  Ini sengaja: sesi transfer itu singkat.
- Nggak ada refresh token di v1. Waktu token kadaluarsa, guest login
  ulang. Frontend nampilin modal "sesi kadaluarsa" dengan prompt login ulang.

### 2.5 Model operasi file

Semua operasi lewat API contract. UI dukung:

| Operasi          | Endpoint                        | Catatan                        |
|------------------|---------------------------------|--------------------------------|
| Browse direktori | `GET /api/files`                | Listing path-relatif           |
| Preview          | `GET /api/files/download?inline=1` | Disposition inline buat render browser |
| Download         | `GET /api/files/download`       | Disposition attachment         |
| Upload           | `POST /api/files/upload`        | Multipart, XHR progress        |
| Edit teks        | `GET/PUT /api/files/content`    | UTF-8 teks aja, ≤ 2 MiB        |
| Rename           | `POST /api/files/rename`        | Satu item                      |
| Hapus            | `DELETE /api/files`             | Satu item atau direktori rekursif |
| Bikin direktori  | `POST /api/files/mkdir`         | Satu level atau nested         |

Model concurrency:
- v1 nganggep satu Host, sedikit Guest, kebanyakan akses serial.
- Optimistic concurrency untuk edit teks via `if_modified_since`.
- Nggak ada file locking buat upload binary; last-write-wins masih
  oke (guest jarang nyentuh file yang sama bareng-bareng di pemakaian LAN).

### 2.6 Model preview

Preview itu **render native browser via URL download inline**.
Nggak ada transcoding server-side, nggak ada thumbnail di v1.

| Kind file | Cara preview jalan                                            |
|-----------|---------------------------------------------------------------|
| text      | Fetch konten via `/api/files/content`, render di `<textarea>` |
| image     | `<img src="/api/files/download?path=...&inline=1&token=...">` |
| video     | `<video controls src="...">` dengan dukungan Range buat seek  |
| audio     | `<audio controls src="...">`                                  |
| pdf       | `<iframe src="...">` (Desktop) / pdf.js (Android 7 kalau dibundel) |
| other     | Nggak ada preview; download aja                               |

Deteksi `kind`: backend pakai mapping ekstensi dulu, fallback ke
`other`. Frontend pakai `kind` dari response API; nggak pernah deteksi
ulang.

Edit teks itu enhancement dari preview: preview teks jadi editable
in-place, "Simpan" nge-issue `PUT /api/files/content`.

### 2.7 Discovery

Nggak ada mDNS di v1 (butuh kode native di semua platform).

Discovery lewat:
1. **QR code** — encode IP + port + kode pairing.
2. **Input manual** — guest ngetik `192.168.x.x:8080`.
3. **Tampilan UI host** — host nunjukin IP LAN dan port dengan jelas.

Endpoint `/api/info` bikin guest yang udah tau alamatnya bisa verifikasi
ini server RaaLay sebelum coba login (dipakai frontend buat nampilin
"Nyambung ke DESKTOP-ABC123").

---

## 3. Arsitektur platform

Tiga backend independen, satu frontend bareng. Tiap backend serve file
frontend statis yang sama dan implementasi API contract yang sama.

### 3.1 Windows — Tauri 2 (Rust)

- **Runtime**: Tauri 2 webview + Rust backend.
- **Engine webview**: WebView2 (Chromium-based, udah ada di Windows 10+).
- **Kenapa Tauri**: binary kecil (~5 MB), memori rendah (~50 MB idle),
  WebView2 udah ada di Windows modern.
- **Cara frontend di-serve**: `frontendDist` Tauri nunjuk ke folder
  `frontend/` bareng. Tauri serve via asset protocol-nya.
- **Backend API**: HTTP server Rust (pakai `axum` atau `hyper`) bound
  ke `0.0.0.0:<port>`, serve file statis DAN `/api/*`.
- **Host vs guest**: app Tauri ITU UI host. Auto-login sebagai role
  host. Guest nyambung via browser ke `http://<ip-win>:<port>`.
- **Build**: GitHub Actions di `windows-latest` → `.msi` dan `.exe`.

### 3.2 Linux — Python 3

- **Runtime**: Python 3 sistem (Mint udah bawa 3.10+; API kompatibel
  dengan 3.8+).
- **Kenapa Python**: nol kompilasi, nol dependensi eksternal di luar
  stdlib, gampang diaudit, "langsung jalan" di instalasi Mint apapun.
- **HTTP server**: `http.server.ThreadingHTTPServer` + subclass
  `BaseHTTPRequestHandler` custom. `socketserver` buat concurrency.
- **Kenapa bukan Flask**: Flask oke tapi nambah dependensi. Stdlib
  cukup buat surface API ini.
- **Serve frontend**: folder `frontend/` yang sama di-serve server
  Python di `GET /`.
- **Cara host di-launch**: `python3 raalay.py` dari terminal, atau
  file `.desktop` yang jalanin itu. Nggak ada systemd service by
  default; sesi transfer itu ad-hoc.
- **Auto-login host**: proses Python punya token host internal yang
  ditulis ke file temp yang cuma bisa dibaca user-nya. Browser yang
  dibuka launch script navigate ke
  `http://127.0.0.1:<port>/?host_token=<token>`, dan frontend baca
  `?host_token` buat skip login. (Ini lokal, jadi "token di URL" masih
  oke; tetap single-use.)
- **Build**: nggak ada. Distribusi itu file `.py` + folder `frontend/`.
  Opsional di-package sebagai zip single-file atau installable via
  `install.sh` yang copy ke `~/.local/share/raalay/`.

### 3.3 Android — Native Kotlin + NanoHTTPD

- **Runtime**: app Android native (Kotlin), minSdk 24 (Android 7.0).
- **HTTP server**: NanoHTTPD (library Java single-class, ~50 KB).
- **Kenapa bukan Tauri di Android 7**: versi stok Tauri crash saat
  launch di API 24 karena inkombilitas versi Jackson; workaround butuh
  patch Gradle setiap init. Nggak kompatibel sama goal "ringan,
  siap eksekusi".
- **Kenapa native**: APK paling kecil (~0.5 MB buat server + shell UI),
  kontrol penuh atas lifecycle, nggak ada kejutan versi WebView di
  sisi host (UI host itu view Android native, bukan WebView).
- **Eh tapi kita mau satu frontend!** Betul: UI host di Android itu
  WebView yang nampilin `frontend/` yang sama. App native cuma shell
  di sekitar WebView plus NanoHTTPD. App native NGGAK reimplementasi UI.
- **Cara kerjanya**:
  1. App start → NanoHTTPD bind `127.0.0.1:<port>` dan serve
     `frontend/` dari `assets/` plus `/api/*`.
  2. App nampilin WebView yang load
     `http://127.0.0.1:<port>/?host_token=<token>`
     (pola sama kayak Linux).
  3. App daftarin Foreground Service biar server tetap hidup.
  4. Guest nyambung ke `http://<ip-android>:<port>` dari browser mereka.
- **Constraint WebView Android 7**: frontend WAJIB aman di Chromium 53
  (lihat `api-contract.md` §6). Kalau user punya WebView update, dia
  pakai itu; kalau nggak, dia pakai Chromium 53 stok. Frontend WAJIB
  jalan di dua-duanya.
- **QR scan kamera** di guest Android di luar scope v1 (butuh HTTPS).
  Guest Android pakai input manual atau scan QR pakai app eksternal.
- **Build**: GitHub Actions di `ubuntu-22.04` dengan Android SDK + NDK
  → `.apk`.

### 3.4 Kenapa tiga backend, bukan satu?

Karena "ringan dan kerasa native" punya jawaban optimal yang beda
per OS:

- Windows: WebView2 udah ada; Tauri ngasih binary kecil + tampilan
  native dengan effort minimal.
- Linux: Python 3 udah ada; nol kompilasi, nol deps.
- Android 7: WebView udah tua dan Tauri nggak stabil; NanoHTTPD +
  shell native itu jalur paling ringan yang andal.

Harganya: tiga implementasi kontrak yang sama. Untungnya: satu
frontend yang nggak pernah berubah kalau backend berubah, dan tiap OS
dapet solusi yang beneran paling kecil/ringan.

---

## 4. Strategi frontend

### 4.1 Satu source, banyak runtime

Frontend itu folder file statis:

```
frontend/
├── index.html
├── css/
│   ├── base.css          # tokens, reset, typography
│   ├── layout.css        # app shell, aturan responsif
│   └── components.css    # tombol, card, modal, list item
├── js/
│   ├── api.js            # wrapper fetch/XHR buat kontrak
│   ├── state.js          # state plain-object + pub/sub
│   ├── dom.js            # createEl, query, event helper
│   ├── views/
│   │   ├── login.js
│   │   ├── files.js
│   │   ├── uploads.js
│   │   ├── preview.js
│   │   └── settings.js
│   └── app.js            # bootstrap, router, handling sesi
├── assets/
│   ├── icons/            # SVG inline
│   └── vendor/
│       └── qrcode.js     # qrcode-generator (kecil, MIT)
└── manifest.json         # manifest PWA opsional
```

Nggak ada build step. Nggak ada bundler. Nggak ada transpiler. Ini
disengaja:
- File yang sama harus bisa dibaca dan diedit developer manapun.
- Nggak ada risiko "jalan di toolchain-ku, nggak di toolchain-mu"
  antar OS.
- Nggak ada blob minified di APK (asset Android tetap kecil dan bisa
  diaudit).

### 4.2 Aturan style JavaScript

WAJIB ikut aturan ini biar Chromium 53 jalan:

- Nggak ada `async/await`. Pakai `Promise.then()` / `.catch()`.
- Nggak ada `?.` (optional chaining). Pakai `a && a.b`.
- Nggak ada `??` (nullish coalescing). Pakai `a != null ? a : b`.
- Nggak ada ES modules. Pakai IIFE + global namespace: `window.RL = window.RL || {}`.
- Nggak ada class fields (`class X { y = 1 }`). Pakai constructor assignment.
- Nggak ada `Object.entries`, `Array.from` oke (Chromium 45+).
- `const` / `let` / arrow function / template literal: oke (Chromium 49+).
- `Promise`, `fetch`, `FormData`, `URL`, `Blob`, `FileReader`: oke.
- `XMLHttpRequest` untuk upload dengan progress.
- `WebSocket` untuk event (opsional).
- `localStorage` / `sessionStorage`: oke (pakai `sessionStorage` untuk token).

### 4.3 Aturan style CSS

- Custom properties (`--var`): oke.
- Flexbox: oke, tapi **jangan pakai `gap`** (Chromium 84+). Pakai margin.
- CSS Grid: pakai hemat; grid basic jalan di Chromium 53.
- `@media (prefers-color-scheme)`: NGGAK didukung di Chromium 53.
  Toggle tema harus manual (atribut `data-theme` di `<body>`),
  di-persist di `localStorage`.
- Font stack: `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
  "Helvetica Neue", Arial, sans-serif` — ngasih font native di tiap OS.
- Nggak ada font eksternal (nggak ada Google Fonts) — requirement offline.
- Nggak ada CSS nesting, nggak ada `:has()`, nggak ada `@container`.

### 4.4 Adapter API

`js/api.js` expose satu fungsi per endpoint. Semua fungsi balikin
Promise. Dia yang urus:

- Nambah header `Authorization` dari `sessionStorage`.
- Fallback ke `?token=` untuk URL download/preview (helper
  `RL.api.fileUrl(path, inline)` balikin URL dengan token udah nempel).
- Parse error envelope jadi Promise reject dengan `err.code`,
  `err.message`.
- Upload via XHR dengan callback progress (buat progress bar UI).
- Koneksi WebSocket dengan reconnect/backoff (kalau `capabilities.websocket`).

Nggak ada komponen di `views/` yang ngobrol ke `fetch` langsung. Semua
akses API lewat `api.js`. Ini bikin backend gampang ditukar dan testing
pakai mock jadi gampang.

### 4.5 State management

`js/state.js` nyimpen plain object:

```js
window.RL.state = {
  session: null,          // { token, role, username, expires_at }
  files: [],              // listing direktori sekarang
  currentPath: "",
  uploads: {},            // upload_id -> { name, progress, status }
  theme: "light",
  capabilities: {},       // dari /api/info
  serverInfo: null
};
```

Pub/sub kecil (`RL.on(event, cb)`, `RL.emit(event, data)`) bikin view
bisa reaksi ke perubahan tanpa framework. Event: `session.changed`,
`files.changed`, `upload.progress`, `theme.changed`,
`capabilities.changed`.

Nggak ada reactive proxy, nggak ada virtual DOM. View render pakai
string template ke `innerHTML` (dengan escaping). Ini aman karena semua
nilai yang diinterpolasi lewat `RL.dom.escapeHtml`, dan konten dari user
nggak pernah diinterpolasi raw.

### 4.6 UI responsif & kerasa native

- CSS mobile-first. Breakpoint di 640px ganti sidebar → bottom nav.
- Header nampilin titik status koneksi (hijau = nyambung ke server).
- Touch target ≥ 44px di mobile.
- Nggak ada affordance hover-only (device touch).
- `user-select: none` di tombol, `user-select: text` di area konten.
- Animasi pendek (≤ 150ms) dan CSS-only; nggak ada loop animasi JS.
- Nggak ada icon font eksternal; pakai SVG inline sprite atau emoji.

---

## 5. Model keamanan

### 5.1 Threat model

| Ancaman                                       | Mitigasi                                                        |
|-----------------------------------------------|-----------------------------------------------------------------|
| Device random di LAN coba browse              | Token wajib untuk semua endpoint file; login rate-limited       |
| Guest coba keluar dari folder transfer        | Normalisasi path + cek prefix realpath di tiap backend          |
| Token bocor lewat URL                         | Token di URL di-scope per request (download/preview); nggak pernah di HTML; dihapus dari sessionStorage saat logout |
| Sniffing di LAN                               | v1 HTTP-only; limitation yang diakui. User di LAN nggak terpercaya sebaiknya nggak pakai. |
| Guest upload filename jahat                   | Backend nolak nama dengan `/`, `\`, `..`, karakter kontrol      |
| Brute-force login                             | 5/60s per IP; QR single-use 10 menit                            |
| Server host ketinggalan jalan di Wi-Fi publik | UI host nampilin tombol "Stop server" yang mencolok + auto-stop waktu app exit; nggak ada daemon by default di Windows/Linux |

### 5.2 Non-goal eksplisit untuk v1

- Nggak ada TLS (HTTPS). User di LAN musuh nggak terlindungi.
- Nggak ada enkripsi file yang disimpan.
- Nggak ada audit log aksi guest (cuma request log basic).
- Nggak ada permission per-file. Guest lihat semua isi transfer root.
- Nggak ada proteksi terhadap guest yang punya token buat ngelakuin
  apapun yang bisa dilakuin guest. Token itu bearer credential.

### 5.3 Batas kepercayaan

- Device host: dipercaya. User-nya kontrol server, port, dan transfer root.
- Device guest: nggak dipercaya di layer network, diautentikasi di
  layer aplikasi.
- Folder transfer itu satu-satunya batas kepercayaan di disk. Semua di
  dalamnya bisa diakses guest terautentikasi; semua di luarnya nggak
  bisa dijangkau.

---

## 6. Model network & offline

### 6.1 Requirement network

- Semua komunikasi di jaringan lokal (subnet sama / hotspot).
- Nggak butuh akses internet di titik manapun.
- Nggak ada lookup DNS (frontend nggak pernah resolve hostname; IP
  literal).
- Nggak ada request CDN eksternal. Semua asset dibundel.
- Nggak ada telemetri.

### 6.2 Mode hotspot

Waktu device di hotspot HP tanpa internet:
- Host Android ngiklankan IP hotspot-nya sebagai `host_ip` di `/api/info`.
- Guest nyambung ke IP itu.
- Alur HTTP yang sama jalan persis kayak di LAN Wi-Fi.

### 6.3 Mode gagal

| Kegagalan                        | Perilaku                                                     |
|----------------------------------|--------------------------------------------------------------|
| Server host nggak jalan          | Frontend nampilin "Nggak bisa reach server" saat `/api/info` gagal |
| Guest kehilangan network         | Panggilan API gagal; frontend nampilin banner offline; retry di aksi berikutnya |
| Host restart                     | Semua token invalid; guest dapet `AUTH_REQUIRED` → login ulang |
| Port udah kepakai di host        | Backend bind port kosong berikutnya di 8080–8180 dan laporin di `/api/info` |
| Upload terputus                  | Nggak ada resume di v1; file parsial dibuang backend; frontend nampilin error |
| Token kadaluarsa di tengah sesi  | Panggilan API berikutnya dapet 401 → modal "Sesi kadaluarsa" → login ulang |

---

## 7. Constraint kompatibilitas

### 7.1 Android 7 (API 24) — lantai minimum

- WebView: Chromium 53. Nggak ada optional chaining, nggak ada
  `async/await`, nggak ada ES modules, nggak ada flexbox `gap`, nggak
  ada `prefers-color-scheme`.
- Storage: app-private storage oke buat transfer root
  (`getExternalFilesDir()` atau internal storage). Akses public
  storage di Android 7 pakai permission legacy.
- Foreground service: wajib biar server tetap hidup waktu layar mati.
  Android 7 ngizinin foreground service long-running tanpa batasan
  (beda sama 8+).
- Cleartext HTTP: diizinin by default di Android 7
  (`android:usesCleartextTraffic="true"` di manifest atau target SDK 27).
- UI host di Android itu WebView, yang pakai WebView sistem (Chromium 53
  di Android 7 stok). Semua constraint frontend berlaku.

### 7.2 Windows 10 22H2 / 11

- WebView2 diasumsikan ada. Kalau nggak ada, installer Tauri bisa
  bundel (Tauri dukung lewat `webview2InstallMode`). Default: asumsiin
  ada; installer fallback yang urus sisanya.
- Toolchain MSVC cuma butuh waktu build, nggak waktu runtime.

### 7.3 Linux Mint XFCE (21+)

- Python 3.10+ ada by default.
- Nggak butuh package Python eksternal (cuma stdlib).
- Nggak butuh dependensi WebKitGTK (backend ini serve ke browser guest,
  apapun yang guest punya; UI host dibuka di browser host sendiri,
  misal Firefox di Mint).
- Di Mint, Firefox itu browser default dan fully kompatibel
  Chromium-53+.

---

## 8. Strategi handling error

- Setiap panggilan API yang gagal ngasilin salah satu kode di
  `api-contract.md` §1.4. Frontend mapping kode ke pesan user-facing:
  - `AUTH_REQUIRED` → "Silakan login lagi"
  - `AUTH_FAILED` → "Username atau password salah"
  - `RATE_LIMITED` → "Kebanyakan percobaan. Coba lagi semenit."
  - `INVALID_PATH` → "File ini nggak bisa diakses"
  - `TOO_LARGE` → "File kegedean (max X MB)"
  - `CONFLICT` → "File dengan nama ini udah ada"
  - `NOT_IMPLEMENTED` → sembunyiin fiturnya (capability mismatch)
  - `INTERNAL` → "Error server" + tombol retry
- Nggak ada alert() di production (mockup pakai itu). Pakai komponen toast.
- Error nggak pernah bocorin stack trace atau path server ke guest.

---

## 9. Log keputusan desain

### D1. Tiga backend, satu frontend
- **Keputusan**: Windows=Tauri/Rust, Linux=Python 3, Android=Kotlin+NanoHTTPD.
- **Alasan**: "ringan dan native" punya jawaban beda per OS; Tauri nggak
  stabil di Android 7; Python udah ada di Linux; Tauri ideal di Windows.
- **Trade-off**: tiga implementasi buat dirawat, tapi share kontrak dan
  frontend, dan masing-masing kecil.

### D2. Nggak ada build step buat frontend
- **Keputusan**: vanilla HTML/CSS/JS, nggak ada bundler, nggak ada transpiler.
- **Alasan**: constraint Chromium 53 maksa kode konservatif; nggak ada
  build berarti nggak ada toolchain drift; gampang di-embed di asset APK.
- **Trade-off**: nggak ada sistem module (pakai IIFE namespace); nggak
  ada tree-shaking (frontend udah kecil).

### D3. HTTP only (nggak ada TLS) di v1
- **Keputusan**: HTTP LAN-only.
- **Alasan**: self-signed cert di LAN ngerusak WebView/`<video>`/kamera
  dengan cara yang nggak konsisten; model kepercayaannya "LAN-ku".
- **Trade-off**: guest di network nggak terpercaya bisa disadap;
  didokumentasi sebagai limitation.

### D4. Nggak ada integrasi clipboard
- **Keputusan**: skip clipboard sepenuhnya di v1.
- **Alasan**: `navigator.clipboard` diblokir di HTTP LAN; bridge
  clipboard native beda per OS; edit teks di preview file udah cover
  use case utama.
- **Trade-off**: nggak bisa copy teks langsung antar guest dan host.
  Workaround: simpan sebagai file `.txt` di folder transfer.

### D5. Pairing QR single-use dan TTL 10 menit
- **Keputusan**: kode QR kadaluarsa; tiap scan ngasilin satu token.
- **Alasan**: isi QR keliatan di layar; TTL pendek ngurangin risiko
  shoulder-surfing.
- **Trade-off**: host harus regenerate QR per guest; oke buat transfer
  sekali-sekali.

### D6. Nggak ada chunked upload, nggak ada resume
- **Keputusan**: satu multipart POST per file; max 2 GiB.
- **Alasan**: kecepatan transfer LAN bikin resume nggak perlu buat
  ukuran file tipikal; chunking nambah kompleksitas di tiga backend.
- **Trade-off**: upload besar yang terputus harus mulai dari awal.
  Revisit kalau user feedback minta.

### D7. Token di URL untuk download/preview
- **Keputusan**: `?token=` diterima untuk endpoint download/preview.
- **Alasan**: `<a download>` dan `<img src>` nggak bisa bawa header
  custom; token udah ada di `sessionStorage` dan nggak pernah di HTML
  yang di-render server.
- **Trade-off**: token mungkin muncul di history browser / access log;
  dimitigasi dengan TTL pendek dan token bisa di-revoke.

### D8. Edit teks aja, nggak ada edit binary
- **Keputusan**: `PUT /api/files/content` terima teks UTF-8 ≤ 2 MiB.
- **Alasan**: cover `.txt`, `.md`, `.json`, `.csv`, `.log`, file
  source; edit binary itu masalah beda (encoding, undo, dll.).
- **Trade-off**: nggak bisa edit gambar/PDF in-app.

### D9. Negosiasi capabilities
- **Keputusan**: backend iklanin fitur via `/api/info.capabilities`.
- **Alasan**: Android 7 mungkin nggak punya preview PDF, backend lama
  mungkin nggak punya WebSocket; frontend sembunyiin UI yang nggak
  didukung daripada gagal.
- **Trade-off**: frontend harus cek capabilities sebelum tiap fitur;
  overhead kode minor.

### D10. Foreground service di Android, bukan background
- **Keputusan**: server host cuma jalan waktu app di foreground
  (dengan notifikasi persistent).
- **Alasan**: Android 7 ngizinin foreground service tapi OEM (Xiaomi,
  Huawei) matiin proses background agresif; sesi transfer itu
  interaktif dan foreground masih oke.
- **Trade-off**: layar mati nggak matiin server (foreground service
  jaga hidup) tapi pindah ke app lain oke selama notifikasinya tetap ada.

### D11. Prefix QR code `RL-`
- **Keputusan**: kode QR pairing pakai format `RL-XXXXXX-YYYYYY`.
- **Alasan**: konsisten sama branding RaaLay; gampang dikenali waktu
  muncul di log atau screenshot.
- **Trade-off**: nggak ada; cuma kosmetik.

---

## 10. Di luar scope v1

- Clipboard sync (teks atau gambar)
- Cloud / transfer internet
- Enkripsi at-rest
- Akun user antar sesi
- Koordinasi multi-guest nulis bareng
- Versioning / history file
- Thumbnail gambar/video
- Chunked / resumable upload
- Discovery mDNS / Bonjour
- Host iOS (guest iOS via browser jalan)
- Host macOS (guest macOS via browser jalan)
- Edit file binary
- WebRTC / P2P di luar LAN
- Push notification
- Remote server management (start/stop dari guest)

---

## 11. Glosarium

| Istilah           | Arti                                                        |
|-------------------|-------------------------------------------------------------|
| Host              | Device yang jalanin server; punya transfer root             |
| Guest             | Device yang nyambung ke host buat transfer file             |
| Transfer root     | Satu direktori yang di-expose host (`~/RaaLay`)             |
| Pairing           | Bikin sesi antara host dan guest (password/QR)              |
| Token             | Bearer credential yang dikeluarin waktu login; wajib di semua API file |
| Capabilities      | Feature flag yang dilaporin `/api/info`                     |
| Kind              | Klasifikasi file (`text`, `image`, `video`, `audio`, `pdf`, `archive`, `other`) |
| Disposition inline| `Content-Disposition: inline` — browser render bukan download |
| Kontrak           | Surface API yang dispesifikasiin di `api-contract.md`       |
| Frontend          | Bundle vanilla HTML/CSS/JS tunggal yang dipakai di semua platform |

---

## 12. Hubungan antara dua dokumen

- `api-contract.md` — normatif, spesifikasi byte-level tiap
  request/response. Backend dinilai terhadap ini.
- `ideas-concepts-mechanism.md` (dokumen ini) — jelasin kenapa dan
  mental model-nya. Refer ke kontrak lewat nomor section.

Kalau konflik, `api-contract.md` menang untuk detail implementasi;
dokumen ini menang untuk design intent. Kalau perubahan intent bakal
ngerusak kontrak, dua dokumen harus diupdate di commit yang sama.

---
