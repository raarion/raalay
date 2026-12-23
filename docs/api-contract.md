# Kontrak API — RaaLay

Versi: 1.0
Status: Stabil, siap eksekusi
Berlaku untuk: Backend Windows (Tauri/Rust), Backend Linux (Python 3),
               Backend Android (Kotlin + NanoHTTPD), dan Frontend (vanilla HTML/CSS/JS)

Dokumen ini adalah satu-satunya sumber kebenaran untuk semua komunikasi
HTTP/WebSocket antara Frontend dan Backend manapun. Semua backend
(Windows, Linux, Android) WAJIB implementasi kontrak ini dengan cara
yang persis sama.

Kalau ada backend yang nggak bisa implementasi suatu fitur (misal preview
untuk codec tertentu), backend WAJIB balikin `501 Not Implemented`
dengan format error standar — bukan bentuk response yang beda sendiri.

---

## 1. Konvensi

### 1.1 Base URL

| Konteks                     | Base URL                          |
|-----------------------------|-----------------------------------|
| Host (localhost)            | `http://127.0.0.1:<port>`         |
| Guest di LAN                | `http://<ip-host>:<port>`         |
| Android WebView (in-app)    | `http://127.0.0.1:<port>`         |

- Port default: `8080`
- Port bisa diatur waktu startup. Kalau 8080 lagi dipakai, backend
  WAJIB pilih port kosong berikutnya di range 8080–8180 dan laporin
  lewat `/api/info`.
- Semua path di bawah relatif terhadap Base URL.

### 1.2 Content type

- Body request: `application/json` kecuali disebut lain.
- Response binary: MIME asli (`application/octet-stream` sebagai fallback).
- Body upload: `multipart/form-data`.
- Semua response JSON WAJIB UTF-8.

### 1.3 Autentikasi

- Semua endpoint `/api/*` KECUALI `/api/info`, `/api/health`,
  `/api/auth/login`, dan `/api/auth/qr` (tukar kode QR) WAJIB pakai
  token sesi yang valid.
- Token dikirim lewat salah satu:
  - Header: `Authorization: Bearer <token>` (lebih disukai)
  - Query: `?token=<token>` (WAJIB untuk `<a download>` dan `<img src>`,
    soalnya browser nggak bisa tempelin header custom ke request itu)
- Format token: string URL-safe opaque, minimal 32 karakter, dibikin
  backend pakai CSPRNG (`crypto/rand` di Rust/Go, `secrets.token_urlsafe()`
  di Python, `SecureRandom` di Kotlin).

### 1.4 Format error standar

Semua response non-2xx WAJIB balikin JSON bentuk ini:

```json
{
  "error": {
    "code": "AUTH_REQUIRED",
    "message": "Token hilang atau kadaluarsa"
  }
}
```

Daftar kode error (lengkap untuk v1):

| Kode              | HTTP | Arti                                         |
|-------------------|------|----------------------------------------------|
| `AUTH_REQUIRED`   | 401  | Nggak ada token / invalid / kadaluarsa        |
| `AUTH_FAILED`     | 401  | Username atau password salah                  |
| `FORBIDDEN`       | 403  | Udah login tapi nggak boleh (guest coba aksi host) |
| `NOT_FOUND`       | 404  | Resource nggak ada                            |
| `INVALID_PATH`    | 400  | Path keluar dari transfer root atau ngaco     |
| `INVALID_BODY`    | 400  | JSON rusak / field wajib hilang               |
| `TOO_LARGE`       | 413  | File atau request kelebihan batas ukuran      |
| `CONFLICT`        | 409  | Target udah ada (rename/mkdir)                |
| `NOT_IMPLEMENTED` | 501  | Fitur nggak didukung backend ini              |
| `INTERNAL`        | 500  | Error server nggak terduga                    |
| `RATE_LIMITED`    | 429  | Kebanyakan request                            |

### 1.5 Status code

- `200 OK` — sukses ada body
- `204 No Content` — sukses nggak ada body (DELETE, logout)
- `201 Created` — resource dibikin (upload sukses, mkdir)
- Sisanya ikut §1.4

### 1.6 Capabilities

Backend ngasih tau kemampuannya lewat `/api/info`. Frontend WAJIB cek
capabilities dulu sebelum nyoba suatu operasi, terus sembunyiin UI yang
nggak didukung.

Key capabilities (semua boolean):

```
"capabilities": {
  "upload":            true,
  "download":          true,
  "edit_text":         true,
  "preview_text":      true,
  "preview_image":     true,
  "preview_video":     true,
  "preview_audio":     true,
  "preview_pdf":       true,   // false di Android 7 kecuali pdf.js dibundel
  "mkdir":             true,
  "rename":            true,
  "delete":            true,
  "qr_pairing":        true,
  "websocket":         true,
  "max_upload_bytes":  2147483648
}
```

---

## 2. Endpoint

### 2.1 `GET /api/health`

Cek server hidup atau nggak. Nggak butuh auth.

**Response 200:**

```json
{ "ok": true, "uptime_seconds": 1234 }
```

---

### 2.2 `GET /api/info`

Metadata buat discovery. Nggak butuh auth (guest butuh ini sebelum login).

**Response 200:**

```json
{
  "app": "RaaLay",
  "version": "1.0.0",
  "platform": "windows",
  "host_name": "DESKTOP-ABC123",
  "host_ip": "192.168.1.10",
  "port": 8080,
  "requires_auth": true,
  "auth_methods": ["password", "qr"],
  "capabilities": { ... lihat §1.6 ... },
  "transfer_dir_display": "~/RaaLay"
}
```

`platform` ∈ `{"windows", "linux", "android"}`.
`host_ip` itu IP LAN yang host yakin bisa diakses guest.
`transfer_dir_display` sengaja ditampilin pakai `~` biar nggak bocorin
username OS ke QR code yang dibagi-bagi.

---

### 2.3 `POST /api/auth/login`

**Request:**

```json
{ "username": "guest", "password": "rahasia" }
```

**Response 200:**

```json
{
  "token": "eyJhbGciOi...",
  "expires_at": 1700003600,
  "role": "guest"
}
```

`role` ∈ `{"host", "guest"}`. Host yang login dari localhost otomatis
dapet `role: "host"` dengan capabilities penuh.

**Response 401:** `AUTH_FAILED`.

**Rate limit:** 5 percobaan per 60 detik per IP; lewat itu dapet
`RATE_LIMITED`.

---

### 2.4 `POST /api/auth/qr`

Tuker kode pairing QR jadi token sesi. Nggak butuh auth (kode QR-nya
sendiri yang jadi kredensial).

**Request:**

```json
{ "qr_code": "RL-ABC123-XYZ789" }
```

**Response 200:** bentuknya sama kayak `/api/auth/login`.

**Response 401:** `AUTH_FAILED` (kode nggak dikenal, udah kepakai,
atau kadaluarsa).

**Aturan:**
- Kode QR cuma bisa dipakai sekali.
- Kode QR kadaluarsa setelah 10 menit.
- Kode QR dibikin di sisi host dan ditampilin di UI host
  (lihat `/api/auth/qr/generate` di bawah).

---

### 2.5 `GET /api/auth/qr/generate`

Khusus host. Butuh token `role: "host"`.

Bikin kode pairing QR baru plus URL yang mau di-encode.

**Response 200:**

```json
{
  "qr_code": "RL-ABC123-XYZ789",
  "qr_url": "http://192.168.1.10:8080/?qr=RL-ABC123-XYZ789",
  "expires_at": 1700003600
}
```

`qr_url` ini yang host render jadi gambar QR (pakai `qrcode-generator`
di frontend). Guest yang scan dapet URL berisi `?qr=...`, yang nanti
dituker frontend lewat `POST /api/auth/qr`.

---

### 2.6 `POST /api/auth/logout`

**Request:** nggak ada body.

**Response 204.**

Token langsung mati di server.

---

### 2.7 `GET /api/auth/me`

Validasi token yang lagi dipakai.

**Response 200:**

```json
{ "role": "guest", "username": "guest", "expires_at": 1700003600 }
```

**Response 401:** `AUTH_REQUIRED`.

---

## 3. File

### 3.1 Model path

- Path SELALU relatif terhadap transfer root.
- Nggak boleh ada leading slash.
- Nggak boleh ada segmen `..`.
- Nggak boleh ada `\` di platform manapun (normalisasi ke `/`).
- Path kosong `""` artinya transfer root.
- Nama direktori UTF-8, maksimal 255 byte per segmen.
- Nama reserved: segmen yang mulai dengan `.` itu HIDDEN dari listing
  tapi tetap bisa diakses kalau diminta eksplisit (dotfile kelihatan
  cuma kalau `?include_hidden=true`).
- Backend WAJIB nolak path yang setelah dinormalisasi keluar dari
  transfer root dengan `INVALID_PATH`.

### 3.2 `GET /api/files`

Lihat isi direktori.

**Query:**

| Param            | Tipe    | Default | Catatan                              |
|------------------|---------|---------|--------------------------------------|
| `path`           | string  | `""`    | Path direktori relatif root          |
| `include_hidden` | boolean | `false` | Ikutin dotfile                       |

**Response 200:**

```json
{
  "path": "",
  "entries": [
    {
      "name": "notes.txt",
      "path": "notes.txt",
      "type": "file",
      "kind": "text",
      "size": 1024,
      "modified_at": 1699993600,
      "readable": true,
      "writable": true
    },
    {
      "name": "subdir",
      "path": "subdir",
      "type": "directory",
      "size": null,
      "modified_at": 1699990000,
      "readable": true,
      "writable": true
    }
  ]
}
```

`type` ∈ `{"file", "directory"}`.
`kind` (cuma untuk file) ∈ `{"text", "image", "video", "audio", "pdf",
"archive", "other"}`. Backend klasifikasi dari ekstensi + magic bytes
kalau ada; `other` itu fallback valid.
`modified_at` itu Unix seconds (UTC).

**Sorting:** backend balikin ngacak; frontend yang sortir. Default
frontend: direktori dulu, terus file, dua-duanya alfabetis
(case-insensitive).

---

### 3.3 `GET /api/files/download`

**Query:**

| Param   | Tipe   | Wajib | Catatan |
|---------|--------|-------|---------|
| `path`  | string | ya    | Path file relatif root |
| `token` | string | ya    | WAJIB karena `<a download>` |
| `inline`| bool   | nggak | Default `false`. Kalau `true`, pakai `Content-Disposition: inline` |

**Response 200:**
- `Content-Type`: MIME terdeteksi (`application/octet-stream` fallback)
- `Content-Length`: ukuran file
- `Content-Disposition: attachment; filename="<nama>"` untuk download
- `Content-Disposition: inline; filename="<nama>"` kalau `?inline=1`
  (dipakai `<img>`, `<video>`, `<iframe>` preview)
- `Accept-Ranges: bytes` — WAJIB biar video/audio bisa di-seek
- Body: bytes mentah file, dukung header `Range` (206 partial)

**Dukungan Range:**
- `Range: bytes=START-END` → `206 Partial Content` dengan
  `Content-Range: bytes START-END/TOTAL`
- `Range: bytes=START-` → dari START sampai akhir
- `Range: bytes=-N` → N byte terakhir
- Range invalid → `416 Range Not Satisfiable`

**Response 404:** `NOT_FOUND` (termasuk untuk direktori).

---

### 3.4 `POST /api/files/upload`

**Content-Type:** `multipart/form-data`

**Field form:**

| Field        | Tipe   | Wajib | Catatan |
|--------------|--------|-------|---------|
| `file`       | file   | ya    | Part file (nama dari header multipart) |
| `path`       | string | nggak | Direktori target (default `""`) |
| `name`       | string | nggak | Override nama file (default: nama dari multipart) |
| `overwrite`  | bool   | nggak | Default `false`; kalau target udah ada dan `false` → 409 |

**Response 201:**

```json
{
  "path": "notes.txt",
  "name": "notes.txt",
  "size": 1024,
  "modified_at": 1699993600
}
```

**Response 409:** `CONFLICT` (target udah ada, `overwrite=false`).

**Response 413:** `TOO_LARGE` (kelebihan `max_upload_bytes`).

**Progress:**
- Frontend pakai `XMLHttpRequest` dengan `upload.onprogress` buat
  progress bar. `fetch()` NGGAK expose progress upload di Chromium 53.
- Chunked upload NGGAK masuk v1. Max upload ditegakkan backend;
  frontend WAJIB cek `capabilities.max_upload_bytes` sebelum upload
  dan nolak dengan pesan UI kalau kelebihan.

---

### 3.5 `GET /api/files/content`

Baca isi file teks sebagai JSON (buat edit in-browser).

**Query:**

| Param   | Tipe   | Wajib |
|---------|--------|-------|
| `path`  | string | ya    |
| `token` | string | ya    |

**Response 200:**

```json
{
  "path": "notes.txt",
  "content": "Halo\nDunia",
  "encoding": "utf-8",
  "size": 11,
  "modified_at": 1699993600
}
```

**Response 404:** `NOT_FOUND`
**Response 400:** `INVALID_BODY` kalau file bukan teks (byte non-UTF-8,
atau `kind != "text"`). Backend WAJIB nyoba decode UTF-8 dengan
`errors="strict"` dan nolak kalau gagal.

Batas ukuran: backend nolak file > 2 MiB dengan `TOO_LARGE` (edit teks
lebih dari 2 MiB nggak didukung di v1).

---

### 3.6 `PUT /api/files/content`

Tulis balik konten teks.

**Request:**

```json
{
  "path": "notes.txt",
  "content": "Konten baru di sini",
  "encoding": "utf-8",
  "if_modified_since": 1699993600
}
```

`if_modified_since` opsional; kalau dikirim dan `modified_at` file
sekarang beda, backend balikin `409 CONFLICT` (optimistic concurrency).
Frontend BOLEH kirim ini; kalau nggak dikirim, nggak ada pengecekan.

**Response 200:**

```json
{
  "path": "notes.txt",
  "size": 16,
  "modified_at": 1699993700
}
```

**Response 400:** `INVALID_PATH` atau `INVALID_BODY`.
**Response 404:** `NOT_FOUND` (file harus udah ada; bikin baru lewat upload).
**Response 409:** `CONFLICT` kalau `if_modified_since` mismatch.
**Response 413:** `TOO_LARGE` kalau konten > 2 MiB.

---

### 3.7 `DELETE /api/files`

**Query:**

| Param       | Tipe   | Wajib | Catatan |
|-------------|--------|-------|---------|
| `path`      | string | ya    | |
| `token`     | string | ya    | |
| `recursive` | bool   | nggak | Default `false` |

- Kalau `path` direktori dan `recursive=false` → `409 CONFLICT`
  (direktori nggak kosong) atau `400 INVALID_BODY` (selalu nolak).
- Kalau `path` direktori dan `recursive=true` → hapus rekursif.
- Kalau `path` file → hapus.

**Response 204.**

**Response 404:** `NOT_FOUND`.

**Safety:** backend WAJIB nolak hapus transfer root itu sendiri
(`path=""` → `400 INVALID_PATH`).

---

### 3.8 `POST /api/files/mkdir`

**Request:**

```json
{ "path": "subdir/folderbaru" }
```

**Response 201:**

```json
{ "path": "subdir/folderbaru", "created_at": 1699993600 }
```

**Response 409:** `CONFLICT` (udah ada).
**Response 400:** `INVALID_PATH`.

---

### 3.9 `POST /api/files/rename`

**Request:**

```json
{ "from": "lama.txt", "to": "baru.txt" }
```

**Response 200:**

```json
{ "from": "lama.txt", "to": "baru.txt" }
```

**Response 404:** `NOT_FOUND` (sumber nggak ada).
**Response 409:** `CONFLICT` (target udah ada).
**Response 400:** `INVALID_PATH`.

---

### 3.10 `GET /api/files/stat`

Probe metadata ringan.

**Query:** `path` (wajib), `token` (wajib).

**Response 200:**

```json
{
  "name": "notes.txt",
  "path": "notes.txt",
  "type": "file",
  "kind": "text",
  "size": 1024,
  "modified_at": 1699993600,
  "readable": true,
  "writable": true
}
```

**Response 404:** `NOT_FOUND`.

---

## 4. WebSocket

**URL:** `ws://<host>:<port>/ws?token=<token>`

Auth: query param `token` (handshake WebSocket nggak bisa bawa header
custom di browser lama).

**Aktif kalau:** `capabilities.websocket == true`.

**Protokol:** frame teks JSON, satu pesan per frame.

### 4.1 Event Server → Client

```json
{ "event": "upload.progress", "data": { "upload_id": "u1", "bytes_sent": 524288, "total": 1048576 } }
{ "event": "upload.complete", "data": { "upload_id": "u1", "path": "notes.txt", "size": 1048576 } }
{ "event": "file.changed",   "data": { "path": "notes.txt", "action": "created" } }
{ "event": "file.changed",   "data": { "path": "notes.txt", "action": "deleted" } }
{ "event": "file.changed",   "data": { "path": "notes.txt", "action": "modified" } }
{ "event": "session.expiring", "data": { "seconds_left": 60 } }
{ "event": "server.shutdown", "data": {} }
```

`upload.progress` cuma dikirim kalau upload-nya lewat WebSocket
(fitur masa depan) atau kalau backend bisa korelasikan upload HTTP
ke client WS (backend Windows/Linux bisa; Android mungkin skip —
frontend WAJIB tangani absennya event progress dengan graceful dan
andelin XHR progress).

### 4.2 Client → Server

```json
{ "action": "ping" }
{ "action": "subscribe", "topic": "files" }
```

`ping` → server balas `{ "event": "pong" }`.

### 4.3 Perilaku close

- Token invalid → server tutup dengan code `4401`.
- Server shutdown → server tutup dengan code `1001`.

Frontend WAJIB reconnect dengan exponential backoff (1s, 2s, 4s, …,
max 30s) dan re-auth pakai token yang ada.

---

## 5. Requirement keamanan (normatif)

Setiap backend WAJIB:

1. **Cegah path traversal** — tolak path yang setelah normalisasi
   keluar transfer root. Resolve pakai `Path.resolve()` /
   `os.path.realpath` / `File.getCanonicalPath()` terus verifikasi prefix.
2. **Entropi token** — ≥ 32 byte dari CSPRNG sebelum encoding base64/hex.
3. **Lifetime token** — default 8 jam. Token host: 24 jam.
4. **Rate limit login** — 5 percobaan / 60s / IP → `RATE_LIMITED`.
5. **Nggak ada listing di luar transfer root** — `/api/files` WAJIB
   abaikan symlink yang nunjuk keluar root (anggap `404` atau skip).
6. **Bind address** — default `0.0.0.0` (butuh buat guest LAN). UI host
   WAJIB nampilin port yang di-bind dan ngizinin setting port fixed.
   Nggak ada upaya bypass firewall; user diharapkan ngizinin port-nya.
7. **CORS** — backend WAJIB set:
   ```
   Access-Control-Allow-Origin: *
   Access-Control-Allow-Methods: GET, POST, PUT, DELETE, OPTIONS
   Access-Control-Allow-Headers: Authorization, Content-Type
   Access-Control-Max-Age: 600
   ```
   dan tangani preflight `OPTIONS` dengan `204`.
   Aman karena auth pakai token dan token nggak dikirim lewat cookie.
8. **Nggak ada bypass auth di localhost** — localhost NGGAK dipercaya
   by default. Host tetap harus dapet token (lewat `/api/auth/login`
   dengan role host, atau auto-login dari dalam app host).
9. **Log** — jangan pernah log token atau body password.
10. **TLS** — v1 HTTP-only (model kepercayaan LAN). Frontend WAJIB
    NGGAK nganggap HTTPS. Lihat §6 soal mixed-content.

---

## 6. Constraint kompatibilitas frontend (Chromium 53)

Frontend WAJIB jalan di Android 7 System WebView (Chromium 53).
Backend BOLEH ngasumsiin hal-hal ini soal client:

- Nggak ada `async/await`, nggak ada `?.`, nggak ada `??`, nggak ada
  `Array.at`, nggak ada `structuredClone`.
- Nggak ada ES modules (`<script type="module">` gagal). Pakai
  `<script>` dengan IIFE/global namespace.
- `fetch` ADA tapi NGGAK dukung upload progress. Pakai XHR untuk upload.
- `WebSocket` ADA.
- `<video>` dukung H.264 MP4 dan VP8 WebM. Nggak ada `MediaSource`
  buat live streaming di v1.
- `getUserMedia` butuh HTTPS atau localhost. Di HTTP LAN, QR scan
  lewat kamera NGGAK tersedia. Guest WAJIB pakai input manual atau
  scan pakai app QR eksternal.
- `navigator.clipboard` NGGAK tersedia. (Lagi pula di luar scope v1.)
- CSS custom properties ADA.
- Flexbox `gap` NGGAK didukung — pakai margin.
- CSS Grid jalan sebagian; hindari layout grid kompleks.

Backend WAJIB NGGAK kirim `Content-Security-Policy` yang blokir inline
script/style (frontend pakai inline event handler di beberapa tempat).
Kalau CSP ditambah, WAJIB izinin `'unsafe-inline'` untuk `script-src`
dan `style-src`, atau frontend harus direfactor dulu.

---

## 7. Checklist implementasi backend

Setiap backend (Windows/Linux/Android) WAJIB memenuhi:

- [ ] Semua endpoint di §2 dan §3 diimplementasi dengan bentuk response persis.
- [ ] Semua kode error di §1.4 dibalikin dengan envelope persis.
- [ ] Capabilities dilaporin akurat di `/api/info`.
- [ ] Test path traversal lulus (coba `../etc/passwd` → 400).
- [ ] Test range request lulus (video seek jalan di browser).
- [ ] Multipart upload jalan dengan file ≥ 100 MB.
- [ ] Edit teks round-trip jalan (`GET content` → `PUT content` →
      `GET content` balikin teks baru).
- [ ] Expiry token ditegakkan (`expires_at` dihormati).
- [ ] Pairing QR jalan: host generate, guest tukar, token keluar.
- [ ] Preflight CORS ditangani.
- [ ] WebSocket `/ws` terima token, kirim `pong` saat `ping`.
- [ ] `OPTIONS` di setiap endpoint balikin 204 dengan header CORS benar.
- [ ] Log nggak mengandung token atau plaintext password.

---

## 8. Versioning

- Versi kontrak ada di header dokumen ini.
- Backend WAJIB sertakan `"contract_version": "1.0"` di `/api/info`.
- Frontend cek `contract_version` dan kasih warning (non-blocking)
  kalau beda dari punyanya sendiri.
- Perubahan yang nggak backwards-compatible naikin versi minor dan
  WAJIB didokumentasiin di `CHANGELOG.md`.

---



