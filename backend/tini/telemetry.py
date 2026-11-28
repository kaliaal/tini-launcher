"""Opt-in launch reports for the community compatibility service.

Nothing here runs unless the user turns on "Send anonymous launch results"
in Settings (settings.json: "telemetry": true) and an API URL is set.

A report says which game, which settings, which chip family, whether it
worked, and the last part of the log with personal details removed. See
docs/cloud/PRIVACY.md for the full list and what is never sent.

Reports go into an outbox on disk first and are uploaded afterwards, so a
launch never waits on the network and an offline Mac loses nothing. Each
report carries a random report_id; the service counts an id once, so
re-sending after a timeout is always safe.
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from . import __version__, config

SCHEMA = 1
MAX_LOG_CHARS = 32_000
MAX_ATTEMPTS = 10
MAX_AGE_S = 14 * 24 * 3600
TIMEOUT_S = 5

# Mirrors cloud/lambda/compat/rules.py. A shared preset may only set these.
_ENV_KEY_RE = re.compile(r"^(DXVK|MVK_CONFIG)_[A-Z0-9_]{1,40}$")
_ENV_EXTRA = {"WINEESYNC", "WINEMSYNC"}
_ENV_VALUE_RE = re.compile(r"^[A-Za-z0-9_.,:=+-]{0,64}$")
_DLL_RE = re.compile(r"^[a-z0-9_.-]{1,32}$")


def env_key_allowed(key: str) -> bool:
    if key in _ENV_EXTRA:
        return True
    if not _ENV_KEY_RE.match(key):
        return False
    return not (key.endswith("_PATH") or key.endswith("_FILE"))


# Mirrors cloud/lambda/compat/scrub.py. Both sides scrub; the server
# doesn't trust the client to have done it.
_SCRUB = [
    (re.compile(r"/Users/[^/\s\"':]+"), "/Users/~"),
    (re.compile(r"/home/[^/\s\"':]+"), "/home/~"),
    (re.compile(r"([A-Za-z]:[\\/]+users[\\/]+)[^\\/\s\"':]+", re.IGNORECASE), r"\1~"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "<mac>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
]


def scrub(text: str) -> str:
    for pattern, replacement in _SCRUB:
        text = pattern.sub(replacement, text)
    return text


# ---- Paths and settings --------------------------------------------------

def telemetry_dir() -> Path:
    return config.tini_home() / "telemetry"


def outbox_dir() -> Path:
    return telemetry_dir() / "outbox"


def last_dir() -> Path:
    return telemetry_dir() / "last"


def api_url(settings: dict) -> str | None:
    url = (os.environ.get("TINI_API_URL") or settings.get("api_url") or "").strip().rstrip("/")
    if not url:
        return None
    # HTTPS only, except a local test server.
    if url.startswith("https://") or url.startswith("http://127.0.0.1"):
        return url
    return None


def enabled(settings: dict) -> bool:
    return bool(settings.get("telemetry")) and api_url(settings) is not None


def install_id() -> str:
    """A random id created on first use. It isn't derived from the hardware
    or the user, and `tini telemetry forget` replaces it."""
    path = telemetry_dir() / "install-id"
    try:
        value = path.read_text().strip()
        uuid.UUID(value)
        return value
    except (OSError, ValueError):
        value = str(uuid.uuid4())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return value


def forget() -> dict:
    """Drop queued reports and start over with a new install id."""
    removed = 0
    for f in outbox_dir().glob("*.json"):
        f.unlink()
        removed += 1
    (telemetry_dir() / "install-id").unlink(missing_ok=True)
    return {"removed_reports": removed, "install_id": install_id()}


# ---- Host profile --------------------------------------------------------

def chip_family(info: dict) -> str:
    """Coarse hardware class: apple-m1 ... apple-m9, intel-x86 or other.
    The exact model (Pro/Max/Ultra), core count and memory are left out so
    the value can't narrow down a person."""
    cpu = str(info.get("cpu") or "")
    m = re.search(r"Apple M(\d)", cpu)
    if m:
        return f"apple-m{m.group(1)}"
    if info.get("os") == "Darwin" and "Intel" in cpu:
        return "intel-x86"
    return "other"


def macos_major(info: dict) -> str:
    if info.get("os") == "Linux":
        return "linux"
    m = re.match(r"(\d{2})", str(info.get("os_version") or ""))
    return m.group(1) if info.get("os") == "Darwin" and m else "other"


def wine_major_minor(version: str | None) -> str:
    m = re.search(r"(\d{1,2})\.(\d{1,2})", version or "")
    return f"{m.group(1)}.{m.group(2)}" if m else "unknown"


def host_profile(wine_version: str | None = None) -> dict:
    from . import dxvk, system_info  # lazy: system_info probes the host

    info = system_info._helper_info() or system_info._python_info()
    dxvk_version = dxvk.bundle_version() or "none"
    if not re.match(r"^\d\.\d{1,2}(\.\d{1,2})?$", dxvk_version):
        dxvk_version = "none"
    return {"chip": chip_family(info), "macos": macos_major(info),
            "wine": wine_major_minor(wine_version), "dxvk_version": dxvk_version}


def shareable_config(preset) -> dict:
    """The settings a report describes: only the parts other people could
    reuse, with anything outside the allowlist left out."""
    return {
        "windows_version": preset.windows_version,
        "arch": preset.arch,
        "dxvk": preset.dxvk,
        "dll_overrides": {k.lower(): v for k, v in sorted(preset.dll_overrides.items())
                          if _DLL_RE.match(k.lower())},
        "env": {k: v for k, v in sorted(preset.env.items())
                if env_key_allowed(k) and _ENV_VALUE_RE.match(v)},
    }


# ---- Reports -------------------------------------------------------------

def outcome_for(exit_code: int, duration_s: float) -> str:
    """success: exited cleanly after at least a minute of play.
    crash: any non-zero exit (or killed by a signal).
    short_exit: clean exit in under a minute, often a launcher handing off
    to the real game; the service counts these for neither side."""
    min_s = float(os.environ.get("TINI_SUCCESS_AFTER_S", "60"))
    if exit_code != 0:
        return "crash"
    return "success" if duration_s >= min_s else "short_exit"


def read_log_tail(log_file: Path, limit: int = MAX_LOG_CHARS) -> str:
    try:
        with open(log_file, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - limit * 2))
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return scrub(text)[-limit:]


def build_report(skeleton: dict, exit_code: int, duration_s: float, log_file: Path) -> dict:
    return {
        **skeleton,
        "schema": SCHEMA,
        "report_id": str(uuid.uuid4()),
        "install_id": install_id(),
        "outcome": outcome_for(exit_code, duration_s),
        "exit_code": int(exit_code),
        "duration_s": int(duration_s),
        "log_tail": read_log_tail(log_file),
    }


def queue(report: dict) -> Path:
    outbox_dir().mkdir(parents=True, exist_ok=True)
    path = outbox_dir() / f"{report['report_id']}.json"
    entry = {"report": report, "attempts": 0, "created": time.time(), "next_attempt": 0}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry))
    tmp.replace(path)  # atomic: a half-written file is never picked up
    save_last(report["game_id"], {"outcome": report["outcome"], "exit_code": report["exit_code"],
                                  "duration_s": report["duration_s"], "uploaded": False})
    return path


def save_last(game_id: str, data: dict) -> None:
    last_dir().mkdir(parents=True, exist_ok=True)
    data = {**data, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (last_dir() / f"{game_id}.json").write_text(json.dumps(data))


def last(game_id: str) -> dict | None:
    try:
        return json.loads((last_dir() / f"{game_id}.json").read_text())
    except (OSError, ValueError):
        return None


_SIGNATURE_RE = re.compile(r"^[0-9a-f]{16}$")
AI_CHECK_EVERY_S = 60


def refresh_ai(settings: dict, game_id: str, now: float | None = None) -> dict | None:
    """The last report, with its AI diagnosis filled in if one is ready.

    When the rules didn't recognise a crash, the service may answer
    "pending" and ask a model in the background (only if its operator
    turned that on). This asks once, at most every minute, when the GUI
    shows the game. An AI answer is only ever displayed as an unverified
    suggestion; nothing here changes a game's settings.
    """
    data = last(game_id)
    ai = ((data or {}).get("diagnosis") or {}).get("ai") or {}
    url = api_url(settings)
    if ai.get("status") != "pending" or not url or not enabled(settings):
        return data
    sig = ai.get("signature", "")
    now = now if now is not None else time.time()
    if not _SIGNATURE_RE.match(sig) or now - ai.get("checked", 0) < AI_CHECK_EVERY_S:
        return data
    status, body = 0, {}
    try:
        req = urllib.request.Request(f"{url}/v1/diagnoses/{sig}", headers={
            "user-agent": f"tini-launcher/{__version__}"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            status, body = resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        status = e.code
    except (OSError, ValueError):
        pass  # offline: keep "pending", try again later
    if status == 200 and body.get("status") in ("done", "unavailable"):
        new_ai = {k: body.get(k) for k in ("status", "signature", "cause", "fix",
                                           "try_preset", "confidence") if k in body}
    elif status == 404:
        new_ai = {"status": "unavailable", "signature": sig}
    else:
        new_ai = {**ai, "checked": now}
    data["diagnosis"] = {**data["diagnosis"], "ai": new_ai}
    last_dir().mkdir(parents=True, exist_ok=True)
    (last_dir() / f"{game_id}.json").write_text(json.dumps(data))
    return data


def _post(url: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "content-type": "application/json", "user-agent": f"tini-launcher/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def backoff_s(attempts: int) -> float:
    """Exponential backoff with full jitter: up to 1, 2, 4 ... minutes,
    capped at 6 hours. Jitter keeps many launchers that went offline at
    the same moment from all retrying in the same second."""
    return random.uniform(0, min(6 * 3600, 60 * 2 ** attempts))


def flush(settings: dict, now: float | None = None) -> dict:
    """Upload queued reports. Returns counts for the CLI."""
    url = api_url(settings)
    stats = {"sent": 0, "dropped": 0, "waiting": 0}
    if not url or not enabled(settings):
        return stats  # switched off: queued reports stay on disk, unsent
    now = now if now is not None else time.time()
    for path in sorted(outbox_dir().glob("*.json")):
        try:
            entry = json.loads(path.read_text())
        except (OSError, ValueError):
            path.unlink(missing_ok=True)
            stats["dropped"] += 1
            continue
        if entry["attempts"] >= MAX_ATTEMPTS or now - entry["created"] > MAX_AGE_S:
            path.unlink(missing_ok=True)
            stats["dropped"] += 1
            continue
        if entry["next_attempt"] > now:
            stats["waiting"] += 1
            continue
        try:
            status, body = _post(f"{url}/v1/reports", entry["report"])
        except (OSError, ValueError):
            status, body = 0, {}  # offline, DNS, timeout
        report = entry["report"]
        if status == 200:
            path.unlink(missing_ok=True)
            stats["sent"] += 1
            save_last(report["game_id"], {"outcome": report["outcome"],
                                          "exit_code": report["exit_code"],
                                          "duration_s": report["duration_s"], "uploaded": True,
                                          "diagnosis": body.get("diagnosis")})
        elif 400 <= status < 500 and status != 429:
            # The service rejected this report; sending it again won't help.
            path.unlink(missing_ok=True)
            stats["dropped"] += 1
        else:
            entry["attempts"] += 1
            entry["next_attempt"] = now + backoff_s(entry["attempts"])
            path.write_text(json.dumps(entry))
            stats["waiting"] += 1
    return stats


def status(settings: dict) -> dict:
    return {"enabled": enabled(settings), "api_url": api_url(settings),
            "queued": len(list(outbox_dir().glob("*.json"))),
            "community_presets": bool(settings.get("community_presets"))}
