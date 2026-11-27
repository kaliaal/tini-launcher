"""Community presets: the best-rated settings other people reported for a
game on the same chip family, fetched once on a game's first launch.

Order of precedence, lowest to highest:

    bundled games.json  <  community preset  <  the user's own games.json

so a user's hand-written tweak is never overwritten. A community preset
is applied only if it passes the same allowlist the service enforces
(see telemetry.env_key_allowed) and the normal preset validation.
Any network problem means the bundled preset is used, silently.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from . import __version__, config, presets, telemetry

TIMEOUT_S = 3
EMPTY_RETRY_S = 7 * 24 * 3600  # ask again after a week if there was no data yet


def cache_path(game_id: str) -> Path:
    return config.tini_home() / "community" / f"{game_id}.json"


def fetch(url: str, game_id: str, chip: str) -> dict | None:
    q = urllib.parse.urlencode({"chip": chip})
    req = urllib.request.Request(f"{url}/v1/presets/{game_id}?{q}",
                                 headers={"user-agent": f"tini-launcher/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read())
    except (OSError, ValueError, urllib.error.URLError):
        return None


def cached(game_id: str) -> dict | None:
    try:
        return json.loads(cache_path(game_id).read_text())
    except (OSError, ValueError):
        return None


def refresh(settings: dict, game_id: str, chip: str) -> dict | None:
    url = telemetry.api_url(settings)
    if not url:
        return None
    data = fetch(url, game_id, chip)
    if data is not None:
        data["fetched_at"] = time.time()
        path = cache_path(game_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    return data


def clear(game_id: str) -> bool:
    path = cache_path(game_id)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed


def apply(preset: presets.Preset, remote_config: dict) -> presets.Preset | None:
    """Return the preset with the community settings applied, or None if
    the community settings can't be used for it."""
    if not isinstance(remote_config, dict) or remote_config.get("arch") != preset.arch:
        return None  # the exe's architecture decides this, not votes
    env = remote_config.get("env") or {}
    overrides = remote_config.get("dll_overrides") or {}
    if not isinstance(env, dict) or not isinstance(overrides, dict):
        return None
    if not all(isinstance(k, str) and telemetry.env_key_allowed(k) for k in env):
        return None
    raw = preset.to_dict()
    raw.pop("prefix")
    # Keep the preset's own non-shareable env (none of the bundled ones have
    # any today), replace the shareable part.
    kept_env = {k: v for k, v in raw["env"].items() if not telemetry.env_key_allowed(k)}
    raw.update({
        "windows_version": remote_config.get("windows_version"),
        "dxvk": remote_config.get("dxvk"),
        "dll_overrides": dict(overrides),
        "env": {**kept_env, **env},
    })
    try:
        return presets.validate(raw)
    except (presets.PresetError, TypeError, ValueError):
        return None


def resolve(preset: presets.Preset, settings: dict, chip: str, offline: bool = False,
            log: Callable[[str], None] = print) -> tuple[presets.Preset, dict | None]:
    """Pick the preset to launch with. Returns (preset, community info or None)."""
    if not settings.get("community_presets") or not telemetry.api_url(settings):
        return preset, None
    if preset.id in presets.user_override_ids():
        return preset, None
    data = cached(preset.id)
    stale_empty = (data is not None and not data.get("config")
                   and time.time() - data.get("fetched_at", 0) > EMPTY_RETRY_S)
    if (data is None or stale_empty) and not offline:
        data = refresh(settings, preset.id, chip)
    if not data or not data.get("config"):
        return preset, None
    applied = apply(preset, data["config"])
    if applied is None:
        log("Community preset ignored: it didn't pass validation")
        return preset, None
    info = {k: data.get(k) for k in ("basis", "score", "successes", "crashes", "config_hash")}
    log(f"Using community settings ({info['successes']} working launches, "
        f"{info['crashes']} crashes on {info['basis']})")
    return applied, info
