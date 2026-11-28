"""Paths and Wine discovery.

Everything the launcher writes lives under TINI_HOME so a user can wipe it
in one go. On macOS that is ~/Library/Application Support/tini-launcher,
elsewhere ~/.local/share/tini-launcher. Override with the TINI_HOME env var.
"""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
DATA_DIR = BACKEND_DIR / "data"
DXVK_DIR = Path(os.environ.get("TINI_DXVK_DIR", REPO_ROOT / "dxvk"))
NATIVE_BUILD_DIR = REPO_ROOT / "native" / "build"

# Places Wine commonly lands on macOS. Homebrew on Apple Silicon uses
# /opt/homebrew, on Intel /usr/local. Wine Stable/Devel/Staging .app bundles
# ship their own binary (wine64 up to Wine 10, a single wow64 'wine' from 11).
WINE_CANDIDATES = [
    "/opt/homebrew/bin/wine64",
    "/opt/homebrew/bin/wine",
    "/usr/local/bin/wine64",
    "/usr/local/bin/wine",
    "/Applications/Wine Stable.app/Contents/Resources/wine/bin/wine64",
    "/Applications/Wine Stable.app/Contents/Resources/wine/bin/wine",
    "/Applications/Wine Devel.app/Contents/Resources/wine/bin/wine64",
    "/Applications/Wine Devel.app/Contents/Resources/wine/bin/wine",
    "/Applications/Wine Staging.app/Contents/Resources/wine/bin/wine64",
    "/Applications/Wine Staging.app/Contents/Resources/wine/bin/wine",
    # scripts/setup-macos.sh installs here when /Applications isn't writable.
    str(Path.home() / "Applications/Wine Stable.app/Contents/Resources/wine/bin/wine"),
]


def tini_home() -> Path:
    env = os.environ.get("TINI_HOME")
    if env:
        return Path(env).expanduser()
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "tini-launcher"
    return Path.home() / ".local" / "share" / "tini-launcher"


def prefixes_dir() -> Path:
    return tini_home() / "prefixes"


def logs_dir() -> Path:
    return tini_home() / "logs"


def cache_dir() -> Path:
    return tini_home() / "cache"


def find_wine(explicit: str | None = None) -> str | None:
    """Return the path to a usable wine binary, or None.

    Order: explicit argument, $TINI_WINE, wine64/wine on PATH, then the
    well-known macOS install locations above.
    """
    for candidate in (explicit, os.environ.get("TINI_WINE")):
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    for name in ("wine64", "wine"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in WINE_CANDIDATES:
        if os.access(candidate, os.X_OK):
            return candidate
    return None


def find_wineserver(wine: str) -> str | None:
    sibling = Path(wine).with_name("wineserver")
    if os.access(sibling, os.X_OK):
        return str(sibling)
    return shutil.which("wineserver")


def native_helper() -> str | None:
    """Path to the compiled tini-helper, if it has been built."""
    env = os.environ.get("TINI_HELPER")
    if env and os.access(env, os.X_OK):
        return env
    path = NATIVE_BUILD_DIR / "tini-helper"
    return str(path) if os.access(path, os.X_OK) else None
