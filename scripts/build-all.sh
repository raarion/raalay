#!/usr/bin/env bash
# build-all.sh — build semua artefak yang bisa dibikin di mesin ini.
# Windows .msi/.exe cuma bisa di Windows (WebView2/tauri); di Linux, backend
# Rust dibuild headless (server aja). Android butuh SDK.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "=== 1/3 Frontend: nggak ada build step (aturan #9) — verifikasi aja ==="
test -f frontend/index.html && test -f frontend/assets/vendor/qrcode.js
! grep -rEn 'async |await |\?\.|\?\?|gap:' frontend/js frontend/css frontend/index.html
echo "frontend OK (statis murni)"

echo "=== 2/3 Backend Rust (headless di Linux; full tauri di Windows) ==="
(cd backends/windows-tauri/src-tauri && cargo build --release)
echo "Rust binary: backends/windows-tauri/src-tauri/target/release/raalay"

echo "=== 3/3 Android APK (butuh ANDROID_HOME) ==="
if [ -n "${ANDROID_HOME:-}" ] || [ -f backends/android/local.properties ]; then
  (cd backends/android && ./gradlew assembleDebug)
  echo "APK: backends/android/app/build/outputs/apk/debug/app-debug.apk"
else
  echo "SKIP: Android SDK nggak ada (set ANDROID_HOME atau bikin local.properties)"
fi

echo "=== Selesai. Python backend nggak butuh build (stdlib, aturan docs §3.2) ==="
