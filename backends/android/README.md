# RaaLay — Backend Android (Kotlin + NanoHTTPD)

Implementasi kontrak `docs/api-contract.md` di Android 7+ (minSdk 24) pakai
NanoHTTPD (server LAN) + WebView buat UI host.

## Struktur

- `MainActivity.kt` — start server + foreground service, load WebView ke
  `http://127.0.0.1:<port>/?host_token=<token>` (auto-login host, docs §3.3).
- `server/RaalayServer.kt` — NanoWSD: serve frontend dari `assets` + dispatch
  `/api/*` + upgrade WebSocket `/ws`.
- `server/ApiHandler.kt` — handler endpoint, response sesuai kontrak §2-§3.
- `server/AuthManager.kt` — token store, rate limit 5/60s, QR single-use.
- `server/FileHandler.kt` — operasi file + path safety `File.canonicalFile`.
- `server/WsHandler.kt` — WebSocket ping/pong + broadcast `file.changed`.
- `service/ServerService.kt` — foreground service (`dataSync`) dgn notifikasi
  persistent biar server nggak mati saat layar off (aturan #8).

## Sharing frontend + constants (nggak ada copy manual)

`app/build.gradle.kts`:

```kotlin
sourceSets["main"].assets.srcDirs(
    rootProject.file("../../frontend"),  // frontend bareng
    rootProject.file("../../shared"),    // constants.json
)
```

Frontend dilayani NanoHTTPD dari assets di `/`, konstanta dibaca runtime dari
`assets/constants.json` (aturan #5).

## Build

```bash
cd backends/android
./gradlew assembleDebug
# APK: app/build/outputs/apk/debug/app-debug.apk (harusnya < 5 MB)
```

Cek isi APK (frontend harus masuk):

```bash
unzip -l app/build/outputs/apk/debug/app-debug.apk | grep -E "index.html|css/|js/"
```

## Catatan perilaku

- `preview_pdf` = false di Android (kontrak §1.6: Chromium 53 tanpa pdf.js).
- Login dari WebView host (loopback) otomatis role `host` (kontrak §2.3).
- Cleartext HTTP diizinkan (`usesCleartextTraffic` + network_security_config)
  karena v1 HTTP-only (kontrak §5.10).

## CI

Workflow `ci-android.yml` (GitHub Actions): Android SDK disiapkan dari
cmdline-tools resmi Google (license di-accept, `platforms;android-34` +
`build-tools;34.0.0`), lalu `./gradlew assembleDebug --no-daemon`, cek APK
< 5 MB, dan verifikasi `assets/index.html`, `assets/css/`, `assets/js/`,
`assets/constants.json` benar-benar masuk APK.
