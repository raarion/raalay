#!/usr/bin/env bash
# install.sh — pasang RaaLay Linux ke ~/.local/share/raalay + entry desktop
#
# Dua layout yang didukung (perilaku sama persis):
#   1) layout repo   : backends/linux-python/install.sh  — frontend di ../../frontend
#   2) layout zip    : hasil release.yml — semua flat satu folder,
#                      frontend/ + shared/ sebelah install.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${HOME}/.local/share/raalay"
BIN="${HOME}/.local/bin"
APPS="${HOME}/.local/share/applications"

mkdir -p "$DEST" "$BIN" "$APPS"

# copy backend; bersihin dulu biar reinstall nggak ninggalin file lama/nest
rm -rf "$DEST/raalay" "$DEST/raalay.py"
cp -r "$SRC/raalay" "$DEST/"
cp "$SRC/raalay.py" "$DEST/"

# frontend + shared: coba repo root dulu (layout repo), lalu sebelah
# install.sh (layout zip release)
REPO_ROOT="$(cd "$SRC/../.." && pwd)"
SRC_ROOT="$REPO_ROOT"
if [ ! -d "$SRC_ROOT/frontend" ] && [ -d "$SRC/frontend" ]; then
  SRC_ROOT="$SRC"
fi
if [ -d "$SRC_ROOT/frontend" ]; then
  rm -rf "$DEST/frontend"
  cp -r "$SRC_ROOT/frontend" "$DEST/frontend"
else
  echo "PERINGATAN: frontend/ nggak ketemu (dicari di $REPO_ROOT dan $SRC)." >&2
  echo "Server bakal menolak start; salin manual folder frontend/ ke $DEST/frontend" >&2
fi
if [ -d "$SRC_ROOT/shared" ]; then
  rm -rf "$DEST/shared"
  cp -r "$SRC_ROOT/shared" "$DEST/shared"
fi

# launcher
cat > "$BIN/raalay" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$DEST/raalay.py" "\$@"
LAUNCH
chmod +x "$BIN/raalay"

# entry desktop
# Exec pakai path absolut: menu nggak selalu punya ~/.local/bin di PATH
sed "s|^Exec=.*|Exec=\"$BIN/raalay\"|" "$SRC/raalay.desktop" > "$APPS/raalay.desktop"
ICONS="${HOME}/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$ICONS"
cp "$SRC/raalay.svg" "$ICONS/"

echo "Terpasang di $DEST"
echo "Jalan: $BIN/raalay   (atau: python3 $DEST/raalay.py)"
