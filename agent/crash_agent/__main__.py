"""Command line: python -m crash_agent path/to/crash.log [--game NAME]

Prints the diagnosis JSON plus run stats. Use --scrub-only to see exactly
what would be sent to the API, without sending anything.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys

from . import agent, guardrails


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crash_agent", description=__doc__.splitlines()[0])
    parser.add_argument("log", help="crash log file, or - for stdin")
    parser.add_argument("--game", help="game name, if you know it")
    parser.add_argument("--scrub-only", action="store_true",
                        help="print the scrubbed log and exit; makes no API call")
    args = parser.parse_args(argv)

    if args.log == "-":
        text = sys.stdin.read()
    else:
        with open(args.log, encoding="utf-8", errors="replace") as f:
            text = f.read()

    if args.scrub_only:
        print(guardrails.scrub_log(text)[0])
        return 0

    result = agent.diagnose(text, game=args.game)
    print(json.dumps(dataclasses.asdict(result), indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
