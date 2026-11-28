#!/usr/bin/env bash
# One-shot setup for tini launcher on macOS.
# Installs Wine + MoltenVK through Homebrew (if missing), Rosetta 2 on Apple
# Silicon, builds the native helper, installs the GUI's node modules, and
# runs the backend self-check. Safe to re-run: every step skips work that is
# already done.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

if [[ "$(uname)" != "Darwin" ]]; then
  echo "This script is for macOS. On Linux, install wine and run 'make -C native' and 'npm install' in gui/." >&2
  exit 1
fi

if [[ "$(uname -m)" == "arm64" ]] && ! /usr/bin/pgrep -q oahd; then
  step "Installing Rosetta 2 (Wine runs x86_64 code through it)"
  softwareupdate --install-rosetta --agree-to-license
fi

if ! command -v brew >/dev/null; then
  echo "Homebrew is required: https://brew.sh" >&2
  exit 1
fi

step "Wine"
if command -v wine64 >/dev/null || command -v wine >/dev/null; then
  echo "found $( (wine64 --version || wine --version) 2>/dev/null )"
else
  brew install --cask --no-quarantine wine-stable
fi

step "MoltenVK (Vulkan on Metal, needed by DXVK)"
brew list molten-vk >/dev/null 2>&1 && echo "found" || brew install molten-vk

step "Python 3"
command -v python3 >/dev/null || brew install python
python3 -c 'import sys; assert sys.version_info >= (3, 9), "Python 3.9+ required"'

step "Native helper"
make -C "$ROOT/native" universal

step "GUI dependencies"
# npm ci wipes node_modules first, which would also delete an Electron that
# was extracted by hand (needed when npm blocks install scripts). Skip it
# when Electron is already in place.
if [[ -f "$ROOT/gui/node_modules/electron/path.txt" && -d "$ROOT/gui/node_modules/electron/dist" ]]; then
  echo "found Electron $(cat "$ROOT/gui/node_modules/electron/package.json" | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p')"
else
  (cd "$ROOT/gui" && npm ci --no-audit --no-fund)
fi

step "Self-check"
(cd "$ROOT/backend" && python3 -m tini dxvk verify && python3 -m tini info)

printf '\nDone. Start the launcher with:  cd gui && npm start\n'
