"""Rules shared by validation on the way in and the presets sent back out.

The launcher applies community presets automatically, so anything stored
here ends up in other people's Wine environment. The allowlist below is
what keeps a malicious report from planting e.g. DYLD_INSERT_LIBRARIES or
WINEDLLPATH (both load arbitrary code) into everyone's launches. The
launcher enforces the same list again before applying a preset.
"""

from __future__ import annotations

import re

GAME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
CHIP_RE = re.compile(r"^(apple-m[1-9]|intel-x86|other)$")
MACOS_RE = re.compile(r"^([0-9]{2}|linux|other)$")
WINE_RE = re.compile(r"^([0-9]{1,2}\.[0-9]{1,2}|unknown)$")
DXVK_RE = re.compile(r"^([0-9]\.[0-9]{1,2}(\.[0-9]{1,2})?|none)$")

OUTCOMES = ("success", "crash", "short_exit")
WINDOWS_VERSIONS = {"winxp", "win7", "win8", "win81", "win10", "win11"}
ARCHES = {"win64", "win32"}
OVERRIDE_MODES = {"n", "b", "n,b", "b,n", ""}
DLL_RE = re.compile(r"^[a-z0-9_.-]{1,32}$")

# Environment variables a community preset may set.
ENV_KEY_RE = re.compile(r"^(DXVK|MVK_CONFIG)_[A-Z0-9_]{1,40}$")
ENV_EXTRA = {"WINEESYNC", "WINEMSYNC"}
ENV_VALUE_RE = re.compile(r"^[A-Za-z0-9_.,:=+-]{0,64}$")

MAX_LOG_CHARS = 32_000
MAX_BODY_BYTES = 64_000


def env_key_allowed(key: str) -> bool:
    if key in ENV_EXTRA:
        return True
    if not ENV_KEY_RE.match(key):
        return False
    # *_PATH and *_FILE variables point DXVK/MoltenVK at files on disk.
    return not (key.endswith("_PATH") or key.endswith("_FILE"))


class Invalid(ValueError):
    """The request is malformed. Maps to HTTP 400 and is never retried."""


def validate_config(cfg) -> dict:
    """Return a normalised copy of the game settings in a report or preset."""
    if not isinstance(cfg, dict):
        raise Invalid("config must be an object")
    unknown = set(cfg) - {"windows_version", "arch", "dxvk", "dll_overrides", "env"}
    if unknown:
        raise Invalid(f"config has unknown keys {sorted(unknown)}")
    if cfg.get("windows_version") not in WINDOWS_VERSIONS:
        raise Invalid("config.windows_version is not a known Windows version")
    if cfg.get("arch") not in ARCHES:
        raise Invalid("config.arch must be win64 or win32")
    if not isinstance(cfg.get("dxvk"), bool):
        raise Invalid("config.dxvk must be true or false")
    overrides = cfg.get("dll_overrides", {})
    env = cfg.get("env", {})
    if not isinstance(overrides, dict) or len(overrides) > 20:
        raise Invalid("config.dll_overrides must be an object with at most 20 entries")
    if not isinstance(env, dict) or len(env) > 20:
        raise Invalid("config.env must be an object with at most 20 entries")
    for dll, mode in overrides.items():
        if not isinstance(dll, str) or not DLL_RE.match(dll) or mode not in OVERRIDE_MODES:
            raise Invalid(f"config.dll_overrides has a bad entry {dll!r}")
    for key, val in env.items():
        if not isinstance(key, str) or not env_key_allowed(key):
            raise Invalid(f"config.env may not set {key!r}")
        if not isinstance(val, str) or not ENV_VALUE_RE.match(val):
            raise Invalid(f"config.env[{key!r}] has a bad value")
    return {
        "windows_version": cfg["windows_version"],
        "arch": cfg["arch"],
        "dxvk": cfg["dxvk"],
        "dll_overrides": dict(sorted(overrides.items())),
        "env": dict(sorted(env.items())),
    }


def validate_report(raw) -> dict:
    """Check every field of a launch report. Unknown fields are rejected so
    a newer client can't send data this version hasn't reviewed."""
    if not isinstance(raw, dict):
        raise Invalid("body must be a JSON object")
    allowed = {"schema", "report_id", "install_id", "game_id", "chip", "macos", "wine",
               "dxvk_version", "config", "outcome", "exit_code", "duration_s", "log_tail"}
    unknown = set(raw) - allowed
    if unknown:
        raise Invalid(f"unknown fields {sorted(unknown)}")
    if raw.get("schema") != 1:
        raise Invalid("schema must be 1")
    checks = [
        ("report_id", UUID_RE), ("install_id", UUID_RE), ("game_id", GAME_ID_RE),
        ("chip", CHIP_RE), ("macos", MACOS_RE), ("wine", WINE_RE), ("dxvk_version", DXVK_RE),
    ]
    for name, pattern in checks:
        value = raw.get(name)
        if not isinstance(value, str) or not pattern.match(value):
            raise Invalid(f"{name} is missing or malformed")
    if raw.get("outcome") not in OUTCOMES:
        raise Invalid(f"outcome must be one of {list(OUTCOMES)}")
    for name, hi in (("exit_code", 2**32), ("duration_s", 7 * 24 * 3600)):
        value = raw.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or not (-(2**31) <= value <= hi):
            raise Invalid(f"{name} must be an integer in range")
    log_tail = raw.get("log_tail", "")
    if not isinstance(log_tail, str) or len(log_tail) > MAX_LOG_CHARS:
        raise Invalid(f"log_tail must be a string of at most {MAX_LOG_CHARS} characters")
    report = {k: raw[k] for k in allowed if k in raw}
    report["config"] = validate_config(raw.get("config"))
    report["log_tail"] = log_tail
    return report
