"""Sort a crash log into a known failure pattern and suggest a fix.

Each pattern is a few regular expressions matched against the scrubbed log
tail. They are checked in order and the first match wins, so the more
specific patterns come first (an anti-cheat service failing to start also
produces a generic page fault further down the log).

The signatures are the error lines Wine, DXVK and MoltenVK print for these
failures. They are a starting set: when the dashboard shows many reports
landing in "unknown", read a few of those logs in S3 and add a pattern.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Pattern:
    name: str
    title: str
    suggestion: str
    regexes: tuple[str, ...]
    try_preset: str | None = None


PATTERNS: tuple[Pattern, ...] = (
    Pattern(
        "anti_cheat",
        "Kernel anti-cheat",
        "This game uses kernel-level anti-cheat, which can't run under Wine. "
        "There is no supported workaround.",
        (r"EasyAntiCheat", r"\bBEService\b", r"BattlEye", r"\bvgk\.sys\b", r"Vanguard"),
    ),
    Pattern(
        "bad_exe_format",
        "Wrong architecture",
        "The .exe doesn't match the prefix's architecture. Use a 64-bit preset "
        "for a 64-bit game (or the -32 preset for a 32-bit one).",
        (r"Bad EXE format", r"is a 64-bit (?:program|executable)"),
    ),
    Pattern(
        "rosetta_missing",
        "Rosetta 2 not installed",
        "Apple Silicon Macs need Rosetta 2 to run Wine. Run: softwareupdate --install-rosetta",
        (r"Bad CPU type in executable",),
    ),
    Pattern(
        "vulkan_missing",
        "Vulkan / MoltenVK not found",
        "DXVK needs Vulkan, which MoltenVK provides on macOS. Install it with "
        "'brew install molten-vk', or use the preset without DXVK.",
        (r"Failed to load vulkan", r"vkCreateInstance.*(?:failed|VK_ERROR)",
         r"libvulkan.*(?:not found|cannot open)", r"libMoltenVK.*(?:not found|image not found)"),
        "generic-wined3d",
    ),
    Pattern(
        "dxvk_device",
        "DXVK couldn't create a device",
        "MoltenVK is missing a Vulkan feature this DXVK version needs. Try the "
        "wined3d (OpenGL) preset, or a Wine build that ships its own DXVK.",
        (r"DxvkInstance: Failed to create device", r"DXVK: No adapters found",
         r"DxvkAdapter: .*(?:not supported|missing)", r"VK_ERROR_INITIALIZATION_FAILED",
         r"VK_ERROR_FEATURE_NOT_PRESENT", r"VK_ERROR_EXTENSION_NOT_PRESENT"),
        "generic-wined3d",
    ),
    Pattern(
        "d3d_feature_level",
        "Direct3D feature level not supported",
        "The game asked for a Direct3D feature level the current renderer doesn't "
        "offer. Try the wined3d preset or a lower graphics setting.",
        (r"D3D11CreateDevice.*(?:feature level|E_INVALIDARG)", r"Unsupported feature level",
         r"D3D_FEATURE_LEVEL_12"),
        "generic-wined3d",
    ),
    Pattern(
        "dotnet_missing",
        ".NET runtime missing",
        "The game needs .NET. Install Wine Mono (Wine offers it on first prefix "
        "setup) or run 'winetricks dotnet48' in the game's prefix.",
        (r"mscoree\.dll.*not found", r"Wine Mono is not installed", r"CLR (?:error|not found)",
         r"err:mscoree"),
    ),
    Pattern(
        "missing_dll",
        "Missing DLL",
        "A runtime DLL the game needs isn't in the prefix. Install the Visual C++ "
        "redistributable ('winetricks vcrun2022') or the DLL named in the log.",
        (r"err:module:import_dll (?:Library|Loading library) (?P<dll>\S+?\.dll)",
         r"(?P<dll>\S+?\.dll) not found", r"err:module:.*could not load"),
    ),
    Pattern(
        "fd_limit",
        "Out of file descriptors",
        "Wine's esync ran out of file descriptors. Build native/tini-helper so the "
        "launcher can raise the limit, or set WINEESYNC=0 for this game.",
        (r"Too many open files", r"esync: up to \d+ objects", r"EMFILE"),
    ),
    Pattern(
        "out_of_memory",
        "Out of memory",
        "The game ran out of memory. Close other apps, lower texture settings, or "
        "use the 64-bit build of the game if there is one.",
        (r"out of memory", r"E_OUTOFMEMORY", r"Failed to allocate"),
    ),
    Pattern(
        "page_fault",
        "Unhandled crash (page fault)",
        "The game crashed inside its own code. Try a different Windows version "
        "(win7 or win10) or the preset without DXVK to see if the renderer is to blame.",
        (r"Unhandled page fault", r"Unhandled exception: page fault",
         r"wine: Unhandled exception 0x[0-9a-fA-F]+", r"EXCEPTION_ACCESS_VIOLATION"),
        "generic-wined3d",
    ),
)

UNKNOWN = Pattern("unknown", "Unknown cause",
                  "No known failure pattern matched. The log was saved so new patterns "
                  "can be added.", ())

_COMPILED = [(p, [re.compile(r, re.IGNORECASE) for r in p.regexes]) for p in PATTERNS]


def classify(log_text: str) -> dict:
    """Return {pattern, title, suggestion, try_preset, detail} for a log."""
    for pattern, regexes in _COMPILED:
        for rx in regexes:
            m = rx.search(log_text)
            if m:
                detail = m.groupdict().get("dll")
                suggestion = pattern.suggestion
                if detail:
                    suggestion = f"{suggestion} (missing: {detail.lower()})"
                return _result(pattern, suggestion, m.group(0)[:200])
    return _result(UNKNOWN, UNKNOWN.suggestion, None)


def _result(p: Pattern, suggestion: str, evidence: str | None) -> dict:
    return {"pattern": p.name, "title": p.title, "suggestion": suggestion,
            "try_preset": p.try_preset, "evidence": evidence}


PATTERN_NAMES = tuple(p.name for p in PATTERNS) + (UNKNOWN.name,)
