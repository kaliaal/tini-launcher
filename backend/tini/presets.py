"""Per-game compatibility presets.

A preset is a recipe for one title: which Windows version Wine should report
(set through winecfg, the same switch a user would flip by hand), which DLLs
to override, whether to use DXVK, extra environment variables, DPI, and
whether the game wants its own prefix.

Presets live in backend/data/games.json. A user file at
$TINI_HOME/games.json is merged on top, so people can add or tweak titles
without editing the repo. Titles that cannot run under Wine at all (kernel
anti-cheat) are listed in backend/data/unsupported.json so the GUI can say
so plainly instead of failing at launch.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import config

# Values winecfg -v accepts that make sense for games.
WINDOWS_VERSIONS = {"winxp", "win7", "win8", "win81", "win10", "win11"}
# Override modes understood by WINEDLLOVERRIDES.
OVERRIDE_MODES = {"n", "b", "n,b", "b,n", ""}
DXVK_DLLS = ("d3d8", "d3d9", "d3d10core", "d3d11", "dxgi")
GRAPHICS_APIS = {"d3d8", "d3d9", "d3d10", "d3d11", "opengl", "vulkan"}
STATUSES = {"platinum", "gold", "silver", "bronze", "untested"}

DEFAULTS = {
    "windows_version": "win10",
    "arch": "win64",
    "dxvk": True,
    "graphics_api": "d3d11",
    "dll_overrides": {},
    "env": {},
    "dpi": None,
    "own_prefix": False,
    "args": [],
    "status": "untested",
    "notes": "",
}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class PresetError(ValueError):
    pass


@dataclass
class Preset:
    id: str
    name: str
    windows_version: str = "win10"
    arch: str = "win64"
    dxvk: bool = True
    graphics_api: str = "d3d11"
    dll_overrides: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    dpi: int | None = None
    own_prefix: bool = False
    args: list[str] = field(default_factory=list)
    status: str = "untested"
    notes: str = ""
    store: str = ""

    @property
    def prefix_name(self) -> str:
        """Games that need isolation get their own prefix; the rest share one
        per architecture, which is what keeps setup fast for the second,
        third, ... game."""
        return self.id if self.own_prefix else f"shared-{self.arch}"

    def effective_overrides(self) -> dict[str, str]:
        """DLL overrides to apply, including DXVK's when DXVK is on."""
        merged: dict[str, str] = {}
        if self.dxvk:
            for dll in DXVK_DLLS:
                merged[dll] = "n,b"
        merged.update(self.dll_overrides)
        return merged

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "windows_version": self.windows_version,
            "arch": self.arch,
            "dxvk": self.dxvk,
            "graphics_api": self.graphics_api,
            "dll_overrides": dict(self.dll_overrides),
            "env": dict(self.env),
            "dpi": self.dpi,
            "own_prefix": self.own_prefix,
            "args": list(self.args),
            "status": self.status,
            "notes": self.notes,
            "store": self.store,
            "prefix": self.prefix_name,
        }


def validate(raw: dict) -> Preset:
    """Turn a raw JSON entry into a Preset, raising PresetError on bad data."""
    data = copy.deepcopy(DEFAULTS)
    data.update(raw)
    pid = data.get("id", "")
    if not ID_RE.match(pid):
        raise PresetError(f"invalid preset id {pid!r} (lowercase letters, digits, dashes)")
    if not data.get("name"):
        raise PresetError(f"{pid}: missing name")
    if data["windows_version"] not in WINDOWS_VERSIONS:
        raise PresetError(f"{pid}: windows_version must be one of {sorted(WINDOWS_VERSIONS)}")
    if data["arch"] not in ("win64", "win32"):
        raise PresetError(f"{pid}: arch must be win64 or win32")
    if data["graphics_api"] not in GRAPHICS_APIS:
        raise PresetError(f"{pid}: graphics_api must be one of {sorted(GRAPHICS_APIS)}")
    if data["status"] not in STATUSES:
        raise PresetError(f"{pid}: status must be one of {sorted(STATUSES)}")
    for dll, mode in data["dll_overrides"].items():
        if not re.match(r"^[A-Za-z0-9_.-]+$", dll) or mode not in OVERRIDE_MODES:
            raise PresetError(f"{pid}: bad dll override {dll}={mode}")
    for key, val in data["env"].items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            raise PresetError(f"{pid}: bad env var name {key!r}")
        if key in ("WINEPREFIX", "WINEARCH"):
            raise PresetError(f"{pid}: {key} is managed by the launcher")
        if key.startswith("PROCESSOR_"):
            raise PresetError(f"{pid}: presets can't change reported CPU identity ({key})")
        data["env"][key] = str(val)
    if data["dpi"] is not None and not (72 <= int(data["dpi"]) <= 480):
        raise PresetError(f"{pid}: dpi must be between 72 and 480")
    known = set(DEFAULTS) | {"id", "name", "store"}
    unknown = set(data) - known
    if unknown:
        raise PresetError(f"{pid}: unknown keys {sorted(unknown)}")
    return Preset(**data)


def _read_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_library(extra: Path | None = None) -> dict[str, Preset]:
    """Load built-in presets, then merge the user's overrides on top."""
    raw = _read_json(config.DATA_DIR / "games.json")
    entries = {g["id"]: g for g in raw["games"]}
    user_file = extra or (config.tini_home() / "games.json")
    if user_file.exists():
        for g in _read_json(user_file).get("games", []):
            base = entries.get(g.get("id"), {})
            entries[g["id"]] = {**base, **g}
    unsupported = load_unsupported()
    library = {}
    for pid, entry in entries.items():
        if pid in unsupported:
            continue  # never let a user file re-enable a blocked title
        library[pid] = validate(entry)
    return library


def user_override_ids() -> set[str]:
    """Ids the user has customised in $TINI_HOME/games.json."""
    user_file = config.tini_home() / "games.json"
    if not user_file.exists():
        return set()
    try:
        return {g.get("id") for g in _read_json(user_file).get("games", [])}
    except (OSError, ValueError):
        return set()


def load_unsupported() -> dict[str, dict]:
    raw = _read_json(config.DATA_DIR / "unsupported.json")
    return {g["id"]: g for g in raw["games"]}


def get(game_id: str) -> Preset:
    game_id = game_id.lower()
    unsupported = load_unsupported()
    if game_id in unsupported:
        entry = unsupported[game_id]
        raise PresetError(f"{entry['name']} is not supported: {entry['reason']}")
    library = load_library()
    if game_id not in library:
        raise PresetError(f"no preset for {game_id!r}; try 'generic-dx11'")
    return library[game_id]
