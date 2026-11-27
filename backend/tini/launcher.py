"""Launch a game executable through Wine using a preset."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import community, config, pe, prefix, telemetry, watch
from .presets import Preset
from .wine import Wine

Log = Callable[[str], None]


class LaunchError(RuntimeError):
    pass


def build_env(preset: Preset, wine: Wine, settings: dict | None = None) -> dict[str, str]:
    """Environment for the game process. Pure function, easy to test."""
    settings = settings or {}
    overrides = preset.effective_overrides()
    env = {
        "WINEPREFIX": str(wine.prefix),
        "WINEARCH": wine.arch,
        "WINEDEBUG": settings.get("winedebug", "-all"),
        # Overrides are also in the registry; setting them here as well means
        # they apply even if the registry write was skipped or reverted.
        "WINEDLLOVERRIDES": ";".join(f"{dll}={mode}" for dll, mode in sorted(overrides.items())),
        # Wine's esync/msync cut syscall overhead for games with many threads.
        "WINEESYNC": "1",
        "WINEMSYNC": "1",
    }
    if preset.dxvk:
        cache = config.cache_dir() / "dxvk" / preset.id
        env.update({
            "DXVK_HUD": settings.get("dxvk_hud", "0") or "0",
            "DXVK_LOG_LEVEL": settings.get("dxvk_log_level", "warn"),
            "DXVK_STATE_CACHE_PATH": str(cache),
            "DXVK_LOG_PATH": str(config.logs_dir()),
        })
        # MoltenVK: let it use Metal argument buffers, which DXVK benefits from.
        env.setdefault("MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS", "1")
    env.update(preset.env)
    return env


def check_exe(exe: Path, preset: Preset) -> None:
    if not exe.is_file():
        raise LaunchError(f"{exe} does not exist")
    if exe.suffix.lower() != ".exe":
        raise LaunchError(f"{exe.name} is not a .exe")
    try:
        need = pe.wine_arch_for_exe(exe)
    except pe.NotPEError as e:
        raise LaunchError(f"{exe.name} is not a Windows executable ({e})") from e
    if need == "win64" and preset.arch == "win32":
        raise LaunchError(f"{exe.name} is 64-bit but preset {preset.id} uses a 32-bit prefix")


def launch(preset: Preset, exe: Path, settings: dict | None = None,
           wine_path: str | None = None, dry_run: bool = False,
           wait: bool = False, log: Log = print) -> dict:
    settings = settings or {}
    exe = Path(exe).expanduser().resolve()
    if not dry_run:
        check_exe(exe, preset)
    sharing = telemetry.enabled(settings) or bool(settings.get("community_presets"))
    profile = None
    if sharing:
        probe = Wine(prefix.prefix_path(preset.prefix_name), preset.arch,
                     wine_path or settings.get("wine_path") or None, dry_run=True)
        profile = telemetry.host_profile(None if dry_run else probe.version())
    preset, community_info = (community.resolve(preset, settings, profile["chip"],
                                                offline=dry_run, log=log)
                              if profile else (preset, None))

    wine = Wine(prefix.prefix_path(preset.prefix_name), preset.arch,
                wine_path or settings.get("wine_path") or None, dry_run=dry_run)

    configured = prefix.configure(wine, preset, settings, log=log)
    env = build_env(preset, wine, settings)
    cmd = [wine.binary, str(exe), *preset.args]

    config.logs_dir().mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_file = config.logs_dir() / f"{preset.id}-{stamp}.log"
    result = {"game": preset.id, "exe": str(exe), "prefix": str(wine.prefix),
              "command": cmd, "log": str(log_file), "configured": configured,
              "community": community_info, "reporting": telemetry.enabled(settings)}

    if dry_run:
        result["env"] = env
        return result

    if preset.dxvk:
        Path(env["DXVK_STATE_CACHE_PATH"]).mkdir(parents=True, exist_ok=True)
    full_env = {**os.environ, **env}
    helper = config.native_helper()
    log(f"Launching {exe.name}")
    if telemetry.enabled(settings) and not wait:
        # Opted in: a detached watcher runs the game so it can see the exit
        # code and queue a report afterwards. The GUI still returns at once.
        ctx = watch.write_context({
            "cmd": cmd, "env": env, "cwd": str(exe.parent), "log_file": str(log_file),
            "settings": {"telemetry": True, "api_url": telemetry.api_url(settings)},
            "skeleton": {"game_id": preset.id, **profile,
                         "config": telemetry.shareable_config(preset)},
        })
        proc = subprocess.Popen([sys.executable, "-m", "tini", "watch", str(ctx)],
                                cwd=str(config.BACKEND_DIR), env=full_env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        result["watcher_pid"] = proc.pid
        return result
    if helper and not wait:
        # The helper detaches the game into its own session, raises the
        # open-file limit (esync needs thousands of fds) and returns the pid.
        out = subprocess.run([helper, "launch", "--log", str(log_file), "--cwd",
                              str(exe.parent), "--", *cmd],
                             env=full_env, capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            raise LaunchError(f"tini-helper failed: {out.stderr.strip()}")
        result["pid"] = json.loads(out.stdout)["pid"]
        return result

    with open(log_file, "ab") as lf:
        proc = subprocess.Popen(cmd, env=full_env, cwd=exe.parent, stdout=lf,
                                stderr=subprocess.STDOUT, start_new_session=True)
    result["pid"] = proc.pid
    if wait:
        result["exit_code"] = proc.wait()
    return result
