"""Host system report: what the launcher is running on and what it can use.

Prefers the native tini-helper (one fork, reads sysctl directly) and falls
back to pure Python when it hasn't been built.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import struct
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


# Rosetta 2 installs its runtime here; the oahd daemon runs while it's present.
ROSETTA_RUNTIME = Path("/Library/Apple/usr/libexec/oah/libRosettaRuntime")

# Apple: Rosetta 2 stays general-purpose through macOS 27. From macOS 28
# only a subset aimed at older games remains, and Apple hasn't said whether
# Wine-based tools fall inside it.
ROSETTA_LAST_FULL_MACOS = 27

_MACHO_CPU = {0x01000007: "x86_64", 0x0100000C: "arm64", 7: "i386", 12: "arm"}


def macho_arches(path: str) -> list[str]:
    """CPU architectures in a Mach-O (thin or universal) binary, [] if not Mach-O."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                return []
            magic = struct.unpack(">I", head[:4])[0]
            if magic in (0xCAFEBABE, 0xCAFEBABF):  # universal (fat), big-endian
                count = struct.unpack(">I", head[4:8])[0]
                if count > 16:  # also the Java class-file magic; not a fat binary
                    return []
                size = 20 if magic == 0xCAFEBABE else 32
                arches = []
                for _ in range(count):
                    entry = f.read(size)
                    if len(entry) < 8:
                        break
                    arches.append(_MACHO_CPU.get(struct.unpack(">I", entry[:4])[0], "unknown"))
                return arches
            if magic in (0xFEEDFACF, 0xFEEDFACE, 0xCFFAEDFE, 0xCEFAEDFE):
                order = "<" if magic in (0xCFFAEDFE, 0xCEFAEDFE) else ">"
                cpu = struct.unpack(order + "I", head[4:8])[0]
                return [_MACHO_CPU.get(cpu, "unknown")]
    except OSError:
        pass
    return []


def wine_binary(wine: str) -> str:
    """The real executable behind a wine path (Homebrew installs a symlink or
    a small shell wrapper pointing into the .app)."""
    real = os.path.realpath(wine)
    if macho_arches(real):
        return real
    try:
        with open(real, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read(4096)
    except OSError:
        return real
    quoted = re.findall(r"[\"']([^\"'\n]*/bin/wine(?:64)?)[\"']", text)
    bare = re.findall(r"(/\S*/bin/wine(?:64)?)(?=\s|$)", text)
    for token in quoted + bare:
        if os.path.exists(token):
            return os.path.realpath(token)
    return real


def rosetta_installed() -> bool:
    if ROSETTA_RUNTIME.exists():
        return True
    try:
        return subprocess.run(["/usr/bin/pgrep", "-q", "oahd"], timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def macos_major(version: str | None) -> int | None:
    try:
        return int(str(version).split(".")[0])
    except (TypeError, ValueError):
        return None


def rosetta_warnings(info: dict) -> list[str]:
    """Plain-language notes about Rosetta 2 for Apple Silicon Macs."""
    if info.get("os") != "Darwin" or not info.get("is_arm"):
        return []
    out = []
    wine_arch = info.get("wine_arch") or []
    needs_rosetta = bool(wine_arch) and "arm64" not in wine_arch
    major = macos_major(info.get("os_version"))
    if not info.get("rosetta_installed"):
        out.append("Rosetta 2 is not installed. Wine for macOS and the games it runs are x86_64 "
                   "code, so install it: softwareupdate --install-rosetta --agree-to-license")
    if needs_rosetta and major is not None and major >= ROSETTA_LAST_FULL_MACOS + 1:
        out.append(f"macOS {major} keeps only a games-focused subset of Rosetta 2. Apple hasn't "
                   "said whether Wine is covered, so this Intel Wine build may stop working. "
                   "Check for an Apple Silicon (arm64) Wine build.")
    elif needs_rosetta and major in (ROSETTA_LAST_FULL_MACOS - 1, ROSETTA_LAST_FULL_MACOS):
        out.append("macOS may warn that Wine \"will not open in macOS 28\". That's about Apple "
                   "removing general Rosetta 2 support after macOS 27. Wine still works on "
                   f"macOS {major}; nothing needs fixing yet.")
    elif needs_rosetta:
        out.append("Wine is an Intel (x86_64) build and runs through Rosetta 2 on this Mac.")
    return out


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
    if info.get("os") == "Darwin" and info.get("is_arm"):
        info["rosetta_installed"] = rosetta_installed()
    info.update({
        "wine": wine,
        "wine_arch": macho_arches(wine_binary(wine)) if wine else [],
        "wine_version": wine_version,
        "moltenvk": find_moltenvk(),
        "dxvk_bundle": dxvk.bundle_version(),
        "dxvk_bundle_ok": not dxvk.verify_bundle(),
        "tini_home": str(config.tini_home()),
        "native_helper": config.native_helper(),
    })
    warnings = []
    if not wine:
        warnings.append("Wine not found. Run scripts/setup-macos.sh, or set the Wine path in Settings.")
    if info.get("os") == "Darwin" and not info["moltenvk"]:
        warnings.append("MoltenVK not found; DXVK needs it on macOS (brew install molten-vk)")
    warnings.extend(rosetta_warnings(info))
    info["warnings"] = warnings
    return info


if __name__ == "__main__":
    for key, val in get_system_info().items():
        print(f"{key}: {val}")
