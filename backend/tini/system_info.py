"""Host system report: what the launcher is running on and what it can use.

Prefers the native tini-helper (one fork, reads sysctl directly) and falls
back to pure Python when it hasn't been built.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from . import config, dxvk

MOLTENVK_PATHS = [
    "/opt/homebrew/lib/libMoltenVK.dylib",
    "/usr/local/lib/libMoltenVK.dylib",
]


def _sysctl(name: str) -> str | None:
    if not shutil.which("sysctl"):
        return None
    try:
        out = subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _python_info() -> dict:
    machine = platform.machine()
    info = {
        "os": platform.system(),
        "os_version": platform.mac_ver()[0] or platform.release(),
        "machine": machine,
        "cpu": _sysctl("machdep.cpu.brand_string") or platform.processor() or machine,
        "cpu_count": os.cpu_count(),
        "memory_bytes": int(_sysctl("hw.memsize") or 0) or None,
        "is_arm": machine.lower() in ("arm64", "aarch64"),
        "rosetta": _sysctl("sysctl.proc_translated") == "1",
        "source": "python",
    }
    return info


def _helper_info() -> dict | None:
    helper = config.native_helper()
    if not helper:
        return None
    try:
        out = subprocess.run([helper, "info"], capture_output=True, text=True, timeout=5)
        data = json.loads(out.stdout)
        data["source"] = "tini-helper"
        return data
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def find_moltenvk() -> str | None:
    for p in MOLTENVK_PATHS:
        if Path(p).exists():
            return p
    return None


def get_system_info() -> dict:
    info = _helper_info() or _python_info()
    wine = config.find_wine()
    wine_version = None
    if wine:
        try:
            wine_version = subprocess.run([wine, "--version"], capture_output=True,
                                          text=True, timeout=15).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            pass
    info.update({
        "wine": wine,
        "wine_version": wine_version,
        "moltenvk": find_moltenvk(),
        "dxvk_bundle": dxvk.bundle_version(),
        "dxvk_bundle_ok": not dxvk.verify_bundle(),
        "tini_home": str(config.tini_home()),
        "native_helper": config.native_helper(),
    })
    warnings = []
    if not wine:
        warnings.append("Wine not found. Install with: brew install --cask wine-stable")
    if info.get("os") == "Darwin" and not info["moltenvk"]:
        warnings.append("MoltenVK not found; DXVK needs it on macOS (brew install molten-vk)")
    if info.get("is_arm") and info.get("os") == "Darwin":
        warnings.append("Apple Silicon: Wine runs x86_64 code through Rosetta 2 "
                        "(softwareupdate --install-rosetta)")
    info["warnings"] = warnings
    return info


if __name__ == "__main__":
    for key, val in get_system_info().items():
        print(f"{key}: {val}")
