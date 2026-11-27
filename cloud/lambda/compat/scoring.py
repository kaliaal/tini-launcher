"""Rank configurations by how likely they are to work.

A raw success ratio is misleading with few reports: one success out of one
launch (100%) would beat 95 out of 100 (95%). The Wilson score lower bound
answers "what success rate are we 95% confident this config beats?",
which rewards configs that have both a good ratio and enough reports.

    1 of 1   -> 0.21
    9 of 10  -> 0.60
    95 of 100 -> 0.89

"short_exit" launches (the process exited cleanly within a minute, which
is often a launcher handing off to the real game) count for neither side.
"""

from __future__ import annotations

import math

Z = 1.96  # 95% confidence
MIN_SAMPLES = 5  # below this a config is never recommended


def wilson_lower_bound(successes: int, crashes: int, z: float = Z) -> float:
    n = successes + crashes
    if n == 0:
        return 0.0
    p = successes / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (centre - margin) / (1 + z * z / n)


def best(items: list[dict], min_samples: int = MIN_SAMPLES) -> dict | None:
    """Pick the best-scoring item that has enough reports, or None."""
    eligible = []
    for item in items:
        s, c = int(item.get("successes", 0)), int(item.get("crashes", 0))
        if s + c >= min_samples:
            eligible.append((wilson_lower_bound(s, c), s + c, item))
    if not eligible:
        return None
    # Ties (same score) go to the config with more evidence.
    eligible.sort(key=lambda t: (t[0], t[1]), reverse=True)
    score, _, item = eligible[0]
    return {**item, "score": round(score, 3)}
