"""Command-line interface. The Electron GUI drives this with --json, which
prints one JSON object per line: {"type": "log"|"result"|"error", ...}.

    python3 -m tini info
    python3 -m tini list [--all]
    python3 -m tini show skyrim-se
    python3 -m tini setup skyrim-se
    python3 -m tini launch skyrim-se ~/Games/Skyrim/SkyrimSE.exe
    python3 -m tini dxvk install|uninstall|status --prefix shared-win64
    python3 -m tini prefix list|delete NAME
    python3 -m tini telemetry status|flush|forget|last GAME
    python3 -m tini community show|refresh|clear GAME
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, community, dxvk, launcher, prefix, presets, system_info, telemetry, watch
from .wine import Wine, WineError


class Output:
    def __init__(self, as_json: bool):
        self.as_json = as_json

    def log(self, message: str) -> None:
        if self.as_json:
            print(json.dumps({"type": "log", "message": message}), flush=True)
        else:
            print(message, flush=True)

    def result(self, data) -> None:
        if self.as_json:
            print(json.dumps({"type": "result", "data": data}), flush=True)
        elif isinstance(data, (dict, list)):
            print(json.dumps(data, indent=2))
        else:
            print(data)

    def error(self, message: str) -> int:
        if self.as_json:
            print(json.dumps({"type": "error", "message": message}), flush=True)
        else:
            print(f"error: {message}", file=sys.stderr)
        return 1


def load_settings(path: str | None) -> dict:
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tini", description="tini launcher backend")
    p.add_argument("--json", action="store_true", help="machine-readable output for the GUI")
    p.add_argument("--settings", help="path to the GUI's settings.json")
    p.add_argument("--wine", help="path to the wine binary")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="report host system and Wine/DXVK status")
    ls = sub.add_parser("list", help="list game presets")
    ls.add_argument("--all", action="store_true", help="include unsupported titles")
    show = sub.add_parser("show", help="show one preset")
    show.add_argument("game")

    setup = sub.add_parser("setup", help="create and configure a game's prefix")
    setup.add_argument("game")
    setup.add_argument("--dry-run", action="store_true")

    ln = sub.add_parser("launch", help="configure the prefix and launch a game")
    ln.add_argument("game")
    ln.add_argument("exe")
    ln.add_argument("--dry-run", action="store_true", help="print what would run")
    ln.add_argument("--wait", action="store_true", help="wait for the game to exit")

    dx = sub.add_parser("dxvk", help="manage DXVK in a prefix")
    dx.add_argument("action", choices=["install", "uninstall", "status", "verify"])
    dx.add_argument("--prefix", default="shared-win64")
    dx.add_argument("--arch", default="win64", choices=["win64", "win32"])

    px = sub.add_parser("prefix", help="manage prefixes")
    px.add_argument("action", choices=["list", "delete"])
    px.add_argument("name", nargs="?")

    tm = sub.add_parser("telemetry", help="opt-in launch reports")
    tm.add_argument("action", choices=["status", "flush", "forget", "last"])
    tm.add_argument("game", nargs="?")

    cm = sub.add_parser("community", help="community presets from the compatibility service")
    cm.add_argument("action", choices=["show", "refresh", "clear"])
    cm.add_argument("game")

    wt = sub.add_parser("watch", help=argparse.SUPPRESS)  # internal, started by launch
    wt.add_argument("context")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = Output(args.json)
    settings = load_settings(args.settings)
    wine_path = args.wine or settings.get("wine_path") or None
    try:
        if args.cmd == "info":
            out.result(system_info.get_system_info())
        elif args.cmd == "list":
            games = [g.to_dict() for g in presets.load_library().values()]
            if args.all:
                for u in presets.load_unsupported().values():
                    games.append({**u, "status": "unsupported"})
            out.result(games)
        elif args.cmd == "show":
            out.result(presets.get(args.game).to_dict())
        elif args.cmd == "setup":
            preset = presets.get(args.game)
            wine = Wine(prefix.prefix_path(preset.prefix_name), preset.arch, wine_path,
                        dry_run=args.dry_run)
            done = prefix.configure(wine, preset, settings, log=out.log)
            out.result({"prefix": str(wine.prefix), "configured": done,
                        "commands": wine.commands if args.dry_run else None})
        elif args.cmd == "launch":
            preset = presets.get(args.game)
            res = launcher.launch(preset, Path(args.exe), settings, wine_path,
                                  dry_run=args.dry_run, wait=args.wait, log=out.log)
            out.result(res)
        elif args.cmd == "dxvk":
            if args.action == "verify":
                problems = dxvk.verify_bundle()
                out.result({"version": dxvk.bundle_version(), "ok": not problems,
                            "problems": problems})
            elif args.action == "status":
                out.result(dxvk.status(prefix.prefix_path(args.prefix), args.arch))
            else:
                wine = Wine(prefix.prefix_path(args.prefix), args.arch, wine_path)
                prefix.create(wine, out.log)
                if args.action == "install":
                    dxvk.install(wine, out.log)
                else:
                    dxvk.uninstall(wine, out.log)
                out.result(dxvk.status(wine.prefix, args.arch))
        elif args.cmd == "prefix":
            if args.action == "list":
                out.result(prefix.list_prefixes())
            else:
                if not args.name:
                    return out.error("prefix delete needs a name")
                out.result({"deleted": prefix.delete(args.name)})
        elif args.cmd == "telemetry":
            if args.action == "status":
                out.result(telemetry.status(settings))
            elif args.action == "flush":
                out.result(telemetry.flush(settings))
            elif args.action == "forget":
                out.result(telemetry.forget())
            else:
                if not args.game:
                    return out.error("telemetry last needs a game id")
                out.result(telemetry.refresh_ai(settings, args.game))
        elif args.cmd == "community":
            if args.action == "show":
                out.result(community.cached(args.game))
            elif args.action == "clear":
                out.result({"cleared": community.clear(args.game)})
            else:
                chip = telemetry.host_profile()["chip"]
                data = community.refresh(settings, args.game, chip)
                if data is None:
                    return out.error("couldn't reach the compatibility service (is the API URL set?)")
                out.result(data)
        elif args.cmd == "watch":
            return watch.run(Path(args.context))
    except (presets.PresetError, launcher.LaunchError, WineError, dxvk.DxvkError) as e:
        return out.error(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
