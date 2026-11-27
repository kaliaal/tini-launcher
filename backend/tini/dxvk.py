"""Install DXVK into a Wine prefix.

DXVK translates Direct3D 8/9/10/11 to Vulkan. On macOS, Vulkan itself is
provided by MoltenVK on top of Metal, so the chain at runtime is
D3D -> DXVK -> Vulkan -> MoltenVK -> Metal.

Layout expected under dxvk/ (the official release tarball layout):
    dxvk/x64/*.dll   64-bit DLLs -> drive_c/windows/system32
    dxvk/x32/*.dll   32-bit DLLs -> drive_c/windows/syswow64 (64-bit prefix)
                                    or system32 (32-bit prefix)

Installing is idempotent: a DLL is only copied when its SHA-256 differs
from what is already in the prefix.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Callable

from . import config, pe
from .presets import DXVK_DLLS

Log = Callable[[str], None]
VERSION_FILE = "VERSION"


class DxvkError(RuntimeError):
    pass


def bundle_version() -> str:
    vf = config.DXVK_DIR / VERSION_FILE
    return vf.read_text().strip() if vf.exists() else "unknown"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _targets(prefix: Path, prefix_arch: str) -> list[tuple[Path, Path, str]]:
    """(source dir, destination dir, expected machine) pairs."""
    win = prefix / "drive_c" / "windows"
    if prefix_arch == "win32":
        return [(config.DXVK_DIR / "x32", win / "system32", "x86")]
    return [
        (config.DXVK_DIR / "x64", win / "system32", "x86_64"),
        (config.DXVK_DIR / "x32", win / "syswow64", "x86"),
    ]


def verify_bundle() -> list[str]:
    """Check every bundled DLL exists and has the right architecture."""
    problems = []
    for sub, expected in (("x64", "x86_64"), ("x32", "x86")):
        for dll in DXVK_DLLS:
            path = config.DXVK_DIR / sub / f"{dll}.dll"
            if not path.exists():
                problems.append(f"missing {sub}/{dll}.dll")
                continue
            try:
                arch = pe.arch_of(path)
            except pe.NotPEError as e:
                problems.append(str(e))
                continue
            if arch != expected:
                problems.append(f"{sub}/{dll}.dll is {arch}, expected {expected}")
    return problems


def install(wine, log: Log = print) -> bool:
    """Copy DXVK DLLs into the prefix. Returns True if anything changed."""
    problems = verify_bundle()
    if problems:
        raise DxvkError("DXVK bundle is incomplete: " + "; ".join(problems))
    changed = False
    for src_dir, dst_dir, _ in _targets(wine.prefix, wine.arch):
        if wine.dry_run and not dst_dir.exists():
            changed = True
            continue
        dst_dir.mkdir(parents=True, exist_ok=True)
        for dll in DXVK_DLLS:
            src, dst = src_dir / f"{dll}.dll", dst_dir / f"{dll}.dll"
            if dst.exists() and _sha256(src) == _sha256(dst):
                continue
            if not wine.dry_run:
                shutil.copy2(src, dst)
            changed = True
    if changed:
        log(f"Installed DXVK {bundle_version()}")
    return changed


def uninstall(wine, log: Log = print) -> None:
    """Remove the overrides and let wineboot restore Wine's builtin DLLs."""
    key = r"HKCU\Software\Wine\DllOverrides"
    for dll in DXVK_DLLS:
        wine.reg_delete(key, dll)
    for _, dst_dir, _ in _targets(wine.prefix, wine.arch):
        for dll in DXVK_DLLS:
            (dst_dir / f"{dll}.dll").unlink(missing_ok=True)
    wine.run("wineboot", "-u")
    log("DXVK removed; Wine's builtin d3d DLLs restored")


def status(prefix: Path, prefix_arch: str = "win64") -> dict:
    result = {}
    for src_dir, dst_dir, _ in _targets(prefix, prefix_arch):
        for dll in DXVK_DLLS:
            src, dst = src_dir / f"{dll}.dll", dst_dir / f"{dll}.dll"
            label = f"{dst_dir.name}/{dll}.dll"
            if not dst.exists():
                result[label] = "missing"
            elif src.exists() and _sha256(src) == _sha256(dst):
                result[label] = "dxvk"
            else:
                result[label] = "other"
    return result
