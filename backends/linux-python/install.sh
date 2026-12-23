#!/usr/bin/env bash
# install.sh — pasang RaaLay Linux ke ~/.local/share/raalay + entry desktop
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${HOME}/.local/share/raalay"
BIN="${HOME}/.local/bin"
APPS="${HOME}/.local/share/applications"

mkdir -p "$DEST" "$BIN" "$APPS"

# copy backend + frontend (frontend dari root repo, bukan copy manual ke folder backend)
cp -r "$SRC/raalay" "$DEST/"
cp "$SRC/raalay.py" "$DEST/"
REPO_ROOT="$(cd "$SRC/../.." && pwd)"
if [ -d "$REPO_ROOT/frontend" ]; then
  rm -rf "$DEST/frontend"
  cp -r "$REPO_ROOT/frontend" "$DEST/frontend"
fi
if [ -d "$REPO_ROOT/shared" ]; then
  rm -rf "$DEST/shared"
  cp -r "$REPO_ROOT/shared" "$DEST/shared"
fi

# launcher
cat > "$BIN/raalay" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$DEST/raalay.py" "\$@"
LAUNCH
chmod +x "$BIN/raalay"

# entry desktop
cp "$SRC/raalay.desktop" "$APPS/"

echo "Terpasang di $DEST"
echo "Jalan: $BIN/raalay   (atau: python3 $DEST/raalay.py)"
