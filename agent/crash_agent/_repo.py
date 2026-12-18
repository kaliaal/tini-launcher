"""Make the rest of the repo importable, so the agent reuses real code.

The rule-based classifier and the scrubber live in cloud/lambda/compat;
the preset library lives in backend/tini. Rather than copy them (and let
the copies drift), we put those folders on sys.path and import them.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

for sub in ("cloud/lambda", "backend"):
    path = str(REPO_ROOT / sub)
    if path not in sys.path:
        sys.path.insert(0, path)

from compat import ai, classifier, scrub  # noqa: E402  (cloud/lambda/compat)
from tini import presets  # noqa: E402               (backend/tini)

__all__ = ["REPO_ROOT", "ai", "classifier", "scrub", "presets"]
