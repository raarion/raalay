#!/usr/bin/env bash
# Hapus program RaaLay. Folder transfer (~/RaaLay) sengaja nggak disentuh.
set -euo pipefail
rm -rf "${HOME}/.local/share/raalay"
rm -f "${HOME}/.local/bin/raalay" \
  "${HOME}/.local/share/applications/raalay.desktop" \
  "${HOME}/.local/share/icons/hicolor/scalable/apps/raalay.svg"
echo "RaaLay dihapus. File di ~/RaaLay tetap ada."
