"""Wine prefix lifecycle: create, configure for a preset, inspect, delete.

Setup cost is dominated by `wineboot` (tens of seconds on first run) and by
each `wine reg`/`winecfg` call (each spins up wineserver). Two things keep
that down:

* Games share a prefix per architecture unless their preset asks for
  isolation, so only the first game pays for `wineboot`.
* After configuring, the applied settings are hashed into
  <prefix>/.tini-state.json. On the next launch, settings that haven't
  changed are skipped entirely.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Callable

from . import config, dxvk
from .presets import Preset
from .wine import Wine

STATE_FILE = ".tini-state.json"
Log = Callable[[str], None]


def prefix_path(name: str) -> Path:
    return config.prefixes_dir() / name


def is_initialized(prefix: Path) -> bool:
    return (prefix / "system.reg").exists() and (prefix / "drive_c").is_dir()


def read_state(prefix: Path) -> dict:
    try:
        return json.loads((prefix / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def write_state(prefix: Path, state: dict) -> None:
    (prefix / STATE_FILE).write_text(json.dumps(state, indent=2, sort_keys=True))


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def create(wine: Wine, log: Log = print) -> None:
    if is_initialized(wine.prefix):
        return
    log(f"Creating {wine.arch} prefix at {wine.prefix} (first run takes a minute)")
    if not wine.dry_run:
        wine.prefix.mkdir(parents=True, exist_ok=True)
    # -u updates/creates the prefix without showing the Mono/Gecko dialogs
    # when WINEDLLOVERRIDES disables them.
    wine.run("wineboot", "-u", extra_env={"WINEDLLOVERRIDES": "mscoree,mshtml="}, timeout=600)
    wine.wait_server()


def set_windows_version(wine: Wine, version: str) -> None:
    wine.run("winecfg", "-v", version)


def set_dpi(wine: Wine, dpi: int) -> None:
    wine.reg_add(r"HKCU\Control Panel\Desktop", "LogPixels", str(dpi), "REG_DWORD")


def set_retina(wine: Wine, enabled: bool) -> None:
    """macOS only: render at native Retina resolution instead of scaled."""
    wine.reg_add(r"HKCU\Software\Wine\Mac Driver", "RetinaMode", "y" if enabled else "n")


def set_dll_overrides(wine: Wine, overrides: dict[str, str], previous: dict[str, str]) -> None:
    key = r"HKCU\Software\Wine\DllOverrides"
    for dll in set(previous) - set(overrides):
        wine.reg_delete(key, dll)
    for dll, mode in overrides.items():
        if previous.get(dll) != mode:
            wine.reg_add(key, dll, mode)


def configure(wine: Wine, preset: Preset, settings: dict | None = None,
              log: Log = print) -> dict:
    """Bring a prefix in line with a preset. Returns a summary of what ran."""
    settings = settings or {}
    create(wine, log)
    state = read_state(wine.prefix)
    done: dict[str, bool] = {}

    desired = {
        "arch": wine.arch,
        "windows_version": preset.windows_version,
        "dpi": preset.dpi or settings.get("dpi") or 96,
        "retina": bool(settings.get("retina", False)),
        "overrides": preset.effective_overrides(),
    }

    if state.get("windows_version") != desired["windows_version"]:
        log(f"Setting Windows version to {desired['windows_version']}")
        set_windows_version(wine, desired["windows_version"])
        done["windows_version"] = True
    if state.get("dpi") != desired["dpi"]:
        log(f"Setting DPI to {desired['dpi']}")
        set_dpi(wine, int(desired["dpi"]))
        done["dpi"] = True
    if state.get("retina") != desired["retina"]:
        set_retina(wine, desired["retina"])
        done["retina"] = True
    if _digest(state.get("overrides", {})) != _digest(desired["overrides"]):
        log("Updating DLL overrides")
        set_dll_overrides(wine, desired["overrides"], state.get("overrides", {}))
        done["overrides"] = True

    if preset.dxvk:
        if dxvk.install(wine, log=log):
            done["dxvk"] = True
    desired["dxvk"] = dxvk.bundle_version() if preset.dxvk else None

    if done:
        wine.wait_server()
    if not wine.dry_run:
        write_state(wine.prefix, {**state, **desired})
    if not done:
        log("Prefix already configured, nothing to change")
    return done


def info(prefix: Path) -> dict:
    state = read_state(prefix)
    return {
        "path": str(prefix),
        "initialized": is_initialized(prefix),
        "state": state,
        "dxvk": dxvk.status(prefix, state.get("arch", "win64")),
    }


def list_prefixes() -> list[dict]:
    root = config.prefixes_dir()
    if not root.exists():
        return []
    return [info(p) | {"name": p.name} for p in sorted(root.iterdir()) if p.is_dir()]


def delete(name: str) -> bool:
    path = prefix_path(name)
    root = config.prefixes_dir().resolve()
    # Only ever delete something that is directly inside our prefixes dir.
    if not path.exists() or path.resolve().parent != root:
        return False
    shutil.rmtree(path)
    return True
