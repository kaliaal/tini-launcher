"""Crash signatures and the excerpt sent to the model.

Two crash logs from different people rarely match byte for byte: thread
ids, addresses, timestamps and counters differ every run. The signature
keeps only the error lines and replaces the parts that vary, so the same
failure on two Macs hashes to the same id. That id is the cache key for AI
diagnoses (docs/adr/0006-ai-crash-diagnosis.md): one model call per
distinct failure, not one per crash.
"""

from __future__ import annotations

import hashlib
import re

from .scrub import scrub

# Lines that say something went wrong. Wine prefixes errors with "err:",
# DXVK with "err:" or "warn:", and fatal exits with "wine:".
_SIGNAL_RE = re.compile(
    r"(^|\s)(err:|wine:|warn:)|unhandled|exception|fatal|failed|error|abort|assert|"
    r"not found|cannot|could not|segmentation|crash",
    re.IGNORECASE,
)
# "fixme:" lines are Wine noting an unimplemented corner; there are often
# hundreds of them and they almost never explain a crash.
_NOISE_RE = re.compile(r"^\s*(?:[0-9a-f]{4}:)?\s*fixme:", re.IGNORECASE)

_VARYING = [
    (re.compile(r"^\s*[0-9a-f]{4}:(?:[0-9a-f]{4}:)?", re.IGNORECASE), ""),  # Wine thread ids
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:\.\d+)?\b"), "<time>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "<date>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "0x?"),
    (re.compile(r"\b[0-9a-fA-F]{8,}\b"), "<hex>"),
    (re.compile(r"\b\d+\b"), "N"),
    (re.compile(r"\s+"), " "),
]

# Long opaque tokens (keys, session ids, base64 blobs) that a game might
# print. The regular scrubber doesn't know about them; the model never
# needs them.
_TOKEN_RE = re.compile(r"[A-Za-z0-9+/_=-]{40,}")
# The excerpt is wrapped in <crash_log> tags in the prompt. A log line that
# closes the tag could otherwise pretend to end the data and start
# instructions.
_TAG_RE = re.compile(r"</?\s*crash_log\s*>", re.IGNORECASE)

MAX_SIGNAL_LINES = 40
MAX_LINE_CHARS = 300
MAX_EXCERPT_CHARS = 6_000
CONTEXT_TAIL_LINES = 15


def signal_lines(log_text: str) -> list[str]:
    out, seen = [], set()
    for line in log_text.splitlines():
        if not line.strip() or _NOISE_RE.match(line) or not _SIGNAL_RE.search(line):
            continue
        norm = normalize(line)
        if norm in seen:
            continue
        seen.add(norm)
        out.append(line)
    return out[-MAX_SIGNAL_LINES:]


def normalize(line: str) -> str:
    for rx, repl in _VARYING:
        line = rx.sub(repl, line)
    return line.strip().lower()[:MAX_LINE_CHARS]


def signature(log_text: str) -> str:
    """16 hex characters identifying this kind of failure."""
    lines = signal_lines(log_text)
    if not lines:  # nothing error-like: fall back to the last lines
        lines = [ln for ln in log_text.splitlines() if ln.strip()][-CONTEXT_TAIL_LINES:]
    canonical = "\n".join(sorted({normalize(ln) for ln in lines}))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def excerpt(log_text: str) -> str:
    """The part of a (already scrubbed) log worth sending to the model:
    the error lines, then the last few lines for context, scrubbed again,
    with long tokens removed and capped in size. Cost and privacy both
    scale with what is sent, so this sends as little as is useful."""
    text = scrub(log_text)
    signal = signal_lines(text)
    tail = [ln for ln in text.splitlines() if ln.strip()][-CONTEXT_TAIL_LINES:]
    parts = []
    if signal:
        parts.append("# error lines\n" + "\n".join(ln[:MAX_LINE_CHARS] for ln in signal))
    parts.append("# last lines\n" + "\n".join(ln[:MAX_LINE_CHARS] for ln in tail))
    out = "\n\n".join(parts)
    out = _TOKEN_RE.sub("<redacted>", out)
    out = _TAG_RE.sub("<tag removed>", out)
    if len(out) > MAX_EXCERPT_CHARS:
        out = out[-MAX_EXCERPT_CHARS:]
    return out
