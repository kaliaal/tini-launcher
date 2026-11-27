"""Minimal PE (Portable Executable) header reader.

Used to check a DLL's or EXE's machine type before copying it into a prefix,
so a 32-bit DXVK DLL never lands in system32 of a 64-bit prefix (which
fails at load time with a confusing "bad EXE format" error), and to pick
win32 vs win64 for a game executable automatically.
"""

from __future__ import annotations

import struct
from pathlib import Path

MACHINE_I386 = 0x014C
MACHINE_AMD64 = 0x8664
MACHINE_ARM64 = 0xAA64

MACHINE_NAMES = {
    MACHINE_I386: "x86",
    MACHINE_AMD64: "x86_64",
    MACHINE_ARM64: "arm64",
}


class NotPEError(ValueError):
    pass


def read_machine(path: str | Path) -> int:
    """Return the COFF Machine field of a PE file."""
    with open(path, "rb") as f:
        dos = f.read(64)
        if len(dos) < 64 or dos[:2] != b"MZ":
            raise NotPEError(f"{path}: missing MZ header")
        (pe_offset,) = struct.unpack_from("<I", dos, 0x3C)
        f.seek(pe_offset)
        sig = f.read(6)
        if len(sig) < 6 or sig[:4] != b"PE\0\0":
            raise NotPEError(f"{path}: missing PE signature")
        (machine,) = struct.unpack_from("<H", sig, 4)
        return machine


def arch_of(path: str | Path) -> str:
    """'x86', 'x86_64', 'arm64' or 'unknown'."""
    return MACHINE_NAMES.get(read_machine(path), "unknown")


def wine_arch_for_exe(path: str | Path) -> str:
    """The prefix architecture a game executable needs."""
    return "win32" if arch_of(path) == "x86" else "win64"
