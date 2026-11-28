#!/usr/bin/env bash
# Put a working Electron binary into gui/node_modules/electron.
#
# Electron's npm package downloads its binary in an install script. Two
# things break that on some Macs: npm set to block install scripts, and
# Electron 36's install.js on Node 26, which exits 0 after extracting only
# LICENSES.chromium.html and version (no Electron.app, no path.txt).
# This script does the same job by hand: download the release zip for this
# Mac's CPU from GitHub, check it against the release's SHASUMS256.txt,
# unzip it into dist/ and write path.txt. It does nothing if Electron is
# already installed; pass --force to reinstall.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/gui/node_modules/electron"
FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

# Overridable for testing on other systems.
PLATFORM="${ELECTRON_PLATFORM:-darwin}"
case "${ELECTRON_ARCH:-$(uname -m)}" in
  arm64|aarch64) ARCH=arm64 ;;
  x86_64|x64)    ARCH=x64 ;;
  *) echo "Unsupported CPU: $(uname -m)" >&2; exit 1 ;;
esac
case "$PLATFORM" in
  darwin) BIN_PATH="Electron.app/Contents/MacOS/Electron" ;;
  linux)  BIN_PATH="electron" ;;
  *) echo "Unsupported platform: $PLATFORM" >&2; exit 1 ;;
esac

if [[ ! -f "$PKG/package.json" ]]; then
  echo "Electron's npm package is missing. Run 'npm ci' in gui/ first." >&2
  exit 1
fi

installed() {
  [[ -f "$PKG/path.txt" && -x "$PKG/dist/$(cat "$PKG/path.txt")" ]]
}

if installed && [[ $FORCE -eq 0 ]]; then
  echo "Electron is installed: $PKG/dist/$(cat "$PKG/path.txt")"
  exit 0
fi

VERSION="$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$PKG/package.json" | head -1)"
[[ -n "$VERSION" ]] || { echo "Can't read Electron's version from $PKG/package.json" >&2; exit 1; }

ZIP="electron-v$VERSION-$PLATFORM-$ARCH.zip"
BASE="https://github.com/electron/electron/releases/download/v$VERSION"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Downloading $ZIP"
curl -fL --retry 3 --progress-bar -o "$TMP/$ZIP" "$BASE/$ZIP"
curl -fsSL --retry 3 -o "$TMP/SHASUMS256.txt" "$BASE/SHASUMS256.txt"

EXPECTED="$(grep " \*\{0,1\}$ZIP\$" "$TMP/SHASUMS256.txt" | awk '{print $1}')"
if command -v shasum >/dev/null; then
  ACTUAL="$(shasum -a 256 "$TMP/$ZIP" | awk '{print $1}')"
else
  ACTUAL="$(sha256sum "$TMP/$ZIP" | awk '{print $1}')"
fi
if [[ -z "$EXPECTED" || "$EXPECTED" != "$ACTUAL" ]]; then
  echo "Checksum mismatch for $ZIP (expected ${EXPECTED:-nothing}, got $ACTUAL)" >&2
  exit 1
fi
echo "Checksum OK"

rm -rf "$PKG/dist"
mkdir -p "$PKG/dist"
unzip -q "$TMP/$ZIP" -d "$PKG/dist"
printf '%s' "$BIN_PATH" > "$PKG/path.txt"

if ! installed; then
  echo "Unzipped, but $PKG/dist/$BIN_PATH is missing" >&2
  exit 1
fi
echo "Electron $VERSION ($PLATFORM-$ARCH) installed: $PKG/dist/$BIN_PATH"
