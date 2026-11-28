#!/usr/bin/env bash
# Install Wine for macOS without Homebrew's wine-stable cask (Homebrew has
# disabled it). Downloads Gcenx's macOS_Wine_builds release, the same build
# the cask used to install, checks a pinned SHA-256, and unpacks
# "Wine Stable.app" into /Applications (or ~/Applications if /Applications
# isn't writable). Does nothing if Wine is already installed; --force
# reinstalls.
#
# The build is x86_64. On Apple Silicon it runs through Rosetta 2, and
# macOS 27 shows a warning that it "will not open in macOS 28". See
# docs/TROUBLESHOOTING.md ("Wine will not open in macOS 28").
set -euo pipefail

WINE_VERSION="11.0_1"
WINE_SHA256="b50dc50ec7f41d58b115a6b685d4d1315ba3c797bd3aa0f49213f2703cb82388"
ARCHIVE="wine-stable-$WINE_VERSION-osx64.tar.xz"
URL="https://github.com/Gcenx/macOS_Wine_builds/releases/download/$WINE_VERSION/$ARCHIVE"
APP="Wine Stable.app"

FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

existing=""
for candidate in wine64 wine; do
  existing="$(command -v "$candidate" || true)"
  [[ -n "$existing" ]] && break
done
for dir in /Applications "$HOME/Applications"; do
  [[ -z "$existing" && -x "$dir/$APP/Contents/Resources/wine/bin/wine" ]] && existing="$dir/$APP/Contents/Resources/wine/bin/wine"
done
if [[ -n "$existing" && $FORCE -eq 0 ]]; then
  echo "found $("$existing" --version 2>/dev/null || echo wine) at $existing"
  exit 0
fi

DEST=/Applications
[[ -w "$DEST" ]] || { DEST="$HOME/Applications"; mkdir -p "$DEST"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "Downloading Wine $WINE_VERSION (about 185 MB)"
curl -fL --retry 3 --progress-bar -o "$TMP/$ARCHIVE" "$URL"

if command -v shasum >/dev/null; then
  ACTUAL="$(shasum -a 256 "$TMP/$ARCHIVE" | awk '{print $1}')"
else
  ACTUAL="$(sha256sum "$TMP/$ARCHIVE" | awk '{print $1}')"
fi
if [[ "$ACTUAL" != "$WINE_SHA256" ]]; then
  echo "Checksum mismatch for $ARCHIVE (expected $WINE_SHA256, got $ACTUAL)" >&2
  exit 1
fi
echo "Checksum OK"

tar -xJf "$TMP/$ARCHIVE" -C "$TMP"
rm -rf "${DEST:?}/$APP"
mv "$TMP/$APP" "$DEST/"
# Downloaded with curl, so there's no quarantine flag; clear it anyway in
# case the archive was fetched with a browser.
xattr -dr com.apple.quarantine "$DEST/$APP" 2>/dev/null || true

WINE="$DEST/$APP/Contents/Resources/wine/bin/wine"
echo "Installed $("$WINE" --version 2>/dev/null || echo "Wine $WINE_VERSION") at $WINE"
