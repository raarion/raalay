#!/usr/bin/env bash
# Pasang / perbarui RaaLay Linux dari branch main dalam satu perintah.
set -euo pipefail
main() {
  local tmp
  tmp="$(mktemp -d)"
  trap "rm -rf '$tmp'" EXIT
  curl -fsSL https://github.com/raarion/raalay/archive/refs/heads/main.tar.gz | tar xz -C "$tmp"
  bash "$tmp/raalay-main/backends/linux-python/install.sh"
}
main
