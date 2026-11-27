"""Run a game, wait for it to exit, and queue a launch report.

Started by launcher.launch() as its own detached process when the user has
opted in to sending launch results, so the GUI returns immediately just as
it does without telemetry:

    python3 -m tini watch <context.json>

The context file holds the command, environment, log path and the report
fields known before launch. It is deleted once the report is queued.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import telemetry


def _raise_fd_limit() -> None:
    # Same job as tini-helper: Wine's esync needs far more than macOS's
    # default 256 open files.
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = 524288 if hard == resource.RLIM_INFINITY else hard
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(target, 524288), hard))
    except (ImportError, ValueError, OSError):
        pass


def write_context(data: dict) -> Path:
    d = telemetry.telemetry_dir() / "running"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{data['skeleton']['game_id']}-{int(time.time() * 1000)}.json"
    path.write_text(json.dumps(data))
    return path


def run(context_path: Path) -> int:
    ctx = json.loads(Path(context_path).read_text())
    log_file = Path(ctx["log_file"])
    _raise_fd_limit()
    start = time.monotonic()
    with open(log_file, "ab") as lf:
        try:
            proc = subprocess.Popen(ctx["cmd"], env={**os.environ, **ctx["env"]},
                                    cwd=ctx["cwd"], stdout=lf, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL)
            code = proc.wait()
        except OSError as e:
            lf.write(f"tini watch: could not start game: {e}\n".encode())
            code = 127
    duration = time.monotonic() - start
    report = telemetry.build_report(ctx["skeleton"], code, duration, log_file)
    telemetry.queue(report)
    Path(context_path).unlink(missing_ok=True)
    telemetry.flush(ctx["settings"])  # also sends anything left from earlier
    return code
