#!/usr/bin/env python3
"""Stand-in for wine64 used by the tests. Records every call to
$FAKE_WINE_LOG and creates the prefix skeleton on `wineboot`."""
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
if args == ["--version"]:
    print("wine-9.0 (fake)")
    sys.exit(0)
with open(os.environ["FAKE_WINE_LOG"], "a") as f:
    f.write(json.dumps({"args": args, "WINEPREFIX": os.environ.get("WINEPREFIX"),
                        "WINEARCH": os.environ.get("WINEARCH"),
                        "WINEDLLOVERRIDES": os.environ.get("WINEDLLOVERRIDES")}) + "\n")
if args and args[0] == "wineboot":
    prefix = Path(os.environ["WINEPREFIX"])
    (prefix / "drive_c" / "windows" / "system32").mkdir(parents=True, exist_ok=True)
    if os.environ.get("WINEARCH") != "win32":
        (prefix / "drive_c" / "windows" / "syswow64").mkdir(parents=True, exist_ok=True)
    (prefix / "system.reg").write_text("WINE REGISTRY Version 2\n")
