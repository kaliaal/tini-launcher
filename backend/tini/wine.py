"""Thin wrapper around invoking Wine tools against one prefix."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import config


class WineError(RuntimeError):
    pass


class Wine:
    def __init__(self, prefix: Path, arch: str = "win64", wine: str | None = None,
                 dry_run: bool = False):
        self.prefix = Path(prefix)
        self.arch = arch
        self.dry_run = dry_run
        found = config.find_wine(wine)
        if not found and not dry_run:
            raise WineError(
                "Wine was not found. Install it with scripts/install-wine.sh, "
                "or set TINI_WINE (or the Wine path in Settings) to the wine binary."
            )
        self.binary = found or "wine"
        self.commands: list[list[str]] = []  # recorded for dry runs and tests

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["WINEPREFIX"] = str(self.prefix)
        env["WINEARCH"] = self.arch
        env.setdefault("WINEDEBUG", "-all")
        if extra:
            env.update(extra)
        return env

    def run(self, *args: str, extra_env: dict[str, str] | None = None,
            check: bool = True, timeout: int | None = 300) -> subprocess.CompletedProcess:
        cmd = [self.binary, *args]
        self.commands.append(cmd)
        if self.dry_run:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        proc = subprocess.run(cmd, env=self.env(extra_env), capture_output=True,
                              text=True, timeout=timeout)
        if check and proc.returncode != 0:
            raise WineError(f"{' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()[-500:]}")
        return proc

    def reg_add(self, key: str, value: str, data: str, kind: str = "REG_SZ") -> None:
        self.run("reg", "add", key, "/v", value, "/t", kind, "/d", data, "/f")

    def reg_delete(self, key: str, value: str) -> None:
        self.run("reg", "delete", key, "/v", value, "/f", check=False)

    def wait_server(self) -> None:
        """Block until wineserver has flushed the registry to disk."""
        if self.dry_run:
            return
        server = config.find_wineserver(self.binary)
        if server:
            subprocess.run([server, "-w"], env=self.env(), timeout=120)

    def version(self) -> str | None:
        try:
            out = subprocess.run([self.binary, "--version"], capture_output=True,
                                 text=True, timeout=15)
            return out.stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None
