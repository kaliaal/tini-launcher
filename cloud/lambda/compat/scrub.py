"""Remove personal details from log text.

Wine logs carry the macOS user name twice: in host paths
(/Users/<name>/...) and in the prefix's Windows profile
(C:\\users\\<name>\\...). They can also echo e-mail addresses, IP
addresses or MAC addresses that a game printed. The launcher scrubs before
it sends; the service scrubs again because it can't trust the client.
"""

from __future__ import annotations

import re

_RULES = [
    # Host home directories.
    (re.compile(r"/Users/[^/\s\"':]+"), "/Users/~"),
    (re.compile(r"/home/[^/\s\"':]+"), "/home/~"),
    # Windows profile inside the prefix, any slash style or case.
    (re.compile(r"([A-Za-z]:[\\/]+users[\\/]+)[^\\/\s\"':]+", re.IGNORECASE), r"\1~"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "<mac>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
]


def scrub(text: str) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text
