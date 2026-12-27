#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo '请在 macOS 上构建 Electron 版。' >&2
  exit 1
fi
arch="${1:-$(uname -m)}"
case "$arch" in
  arm64|x86_64) ;;
  *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac
ANY_MACOS_TARGET_ARCH="$arch" bash packaging/build_macos.sh
lipo dist/AnYCore -verify_arch "$arch"
# Standalone Python has no guarantee of a CA file on a Mac without Homebrew or Python.
.venv-macos-build/bin/python -m pip install certifi
cp "$(.venv-macos-build/bin/python -m certifi)" dist/AnYCore-ca.pem
npm --prefix desktop_electron ci
npm --prefix desktop_electron run dist:mac -- "$arch" --release-layout
version=$(python3 -c 'from bridge.version import VERSION; print(VERSION)')
python3 packaging/make_blockmap.py "desktop_electron/dist/AnY-${version}-macOS-${arch}.dmg"
cd desktop_electron/dist
shasum -a 256 "AnY-${version}-macOS-${arch}.zip" "AnY-${version}-macOS-${arch}.dmg" "AnY-${version}-macOS-${arch}.dmg.blockmap" > "SHA256SUMS-macOS-${arch}.txt"
