"""Guardrails: what goes in, what comes out, and how much a run may spend.

1. scrub_log()      removes personal details BEFORE the log leaves the Mac.
2. OUTPUT_SCHEMA    the shape the final answer must have; validate_output()
                    checks it locally and adds checks a schema can't express.
3. RunBudget        stops a run that takes too many steps, too long, or
                    too many tokens / dollars.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

import jsonschema

from ._repo import ai, classifier, scrub
from .tools import TOOL_NAMES

# --------------------------------------------------------------------------
# 1. Scrub personal info from the log
# --------------------------------------------------------------------------

# Extra rules on top of the service's scrubber (compat/scrub.py already
# handles /Users/<name>, /home/<name>, C:\users\<name>, emails, IPs, MACs).
_EXTRA_RULES = [
    # macOS per-user temp folders: /var/folders/ab/xyz123/T/...
    (re.compile(r"(/private)?/var/folders/[^/\s]+/[^/\s]+"), "/var/folders/~"),
    # External drives are often named after their owner.
    (re.compile(r"/Volumes/[^/\n\"':]+"), "/Volumes/~"),
    # Mac host names: "Kalias-MacBook-Pro.local", "Someones-iMac"
    (re.compile(r"\b[\w-]+-(?:MacBook|iMac|Mac-mini|Mac-Studio|Mac-Pro)[\w-]*(?:\.local)?\b",
                re.IGNORECASE), "<host>"),
    # Environment variables that carry the user name or home folder.
    (re.compile(r"\b(USER|LOGNAME|USERNAME|HOME|USERPROFILE)=\S+"), r"\1=<redacted>"),
]

# Crash logs can be huge. The cause is almost always near the end, so we
# keep the tail. This also caps input tokens before any API call.
MAX_LOG_CHARS = 20_000


def scrub_log(text: str) -> tuple[str, bool]:
    """Return (scrubbed log, was_truncated). Runs before any network call."""
    text = scrub.scrub(text)
    for pattern, replacement in _EXTRA_RULES:
        text = pattern.sub(replacement, text)
    truncated = len(text) > MAX_LOG_CHARS
    if truncated:
        text = text[-MAX_LOG_CHARS:]
    return text, truncated


# --------------------------------------------------------------------------
# 2. The final answer's schema, and checks beyond the schema
# --------------------------------------------------------------------------

CATEGORIES = [p for p in classifier.PATTERN_NAMES if p != "unknown"] + ["other"]

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "diagnosis": {"type": "string"},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "suggested_fix": {"type": "string"},
        "tools_used": {"type": "array", "items": {"type": "string", "enum": list(TOOL_NAMES)}},
    },
    "required": ["category", "diagnosis", "confidence", "suggested_fix", "tools_used"],
    "additionalProperties": False,
}

MAX_TEXT_CHARS = 600


class OutputRejected(Exception):
    """Claude answered, but the answer failed validation."""


def validate_output(text: str, tools_called: list[str]) -> dict:
    """Parse and check the final answer. Raises OutputRejected.

    The API already constrains the answer to OUTPUT_SCHEMA (structured
    outputs), but we check again here: never trust a boundary you don't own,
    and the schema can't express "no links" or "no shell pipes".
    """
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise OutputRejected("answer is not valid JSON") from exc
    try:
        jsonschema.validate(data, OUTPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        raise OutputRejected(f"schema: {exc.message}") from exc

    for key in ("diagnosis", "suggested_fix"):
        value = data[key].strip()
        if not value:
            raise OutputRejected(f"{key} is empty")
        if len(value) > MAX_TEXT_CHARS:
            raise OutputRejected(f"{key} is longer than {MAX_TEXT_CHARS} characters")
        # Same checks the cloud AI worker uses: a prompt-injected log could
        # try to make the answer tell someone to curl | sh or disable SIP.
        # The error names what matched, so a rejection can be debugged.
        if m := ai._URL_RE.search(value):
            raise OutputRejected(f"{key} contains a link ({m.group(0)!r})")
        if m := ai._DANGEROUS_RE.search(value):
            raise OutputRejected(f"{key} contains a risky command ({m.group(0)!r})")

    # Claude reports which tools it used; we know which ones actually ran.
    claimed = set(data["tools_used"])
    if not claimed <= set(tools_called):
        raise OutputRejected(f"tools_used lists tools that never ran: "
                             f"{sorted(claimed - set(tools_called))}")
    return data


# --------------------------------------------------------------------------
# 3. Per-run limits
# --------------------------------------------------------------------------

# US$ per million tokens (input, output), Anthropic list prices, Dec 2026.
# Check https://www.anthropic.com/pricing before relying on these numbers.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


class LimitExceeded(Exception):
    """The run hit one of its limits (steps, time, tokens or cost)."""


@dataclass
class RunLimits:
    max_steps: int = 6             # tool-call rounds before we give up
    timeout_s: float = 90.0        # wall clock for the whole run
    max_tokens: int = 60_000       # input + output tokens, all calls together
    max_cost_usd: float = 0.25


@dataclass
class RunBudget:
    """Tracks one run's spend and raises LimitExceeded when a limit is hit."""

    limits: RunLimits
    model: str
    started: float = field(default_factory=time.monotonic)
    input_tokens: int = 0
    output_tokens: int = 0

    def add_usage(self, usage) -> None:
        # Cached input tokens are billed differently but still count as input.
        self.input_tokens += (usage.input_tokens
                              + (getattr(usage, "cache_read_input_tokens", 0) or 0)
                              + (getattr(usage, "cache_creation_input_tokens", 0) or 0))
        self.output_tokens += usage.output_tokens

    @property
    def cost_usd(self) -> float:
        # Unknown model: assume the most expensive price we know, to stay safe.
        in_price, out_price = PRICES.get(self.model, max(PRICES.values()))
        return (self.input_tokens * in_price + self.output_tokens * out_price) / 1_000_000

    def seconds_left(self) -> float:
        return self.limits.timeout_s - (time.monotonic() - self.started)

    def check(self) -> None:
        """Called before every API request."""
        if self.seconds_left() <= 0:
            raise LimitExceeded(f"timeout after {self.limits.timeout_s:.0f}s")
        if self.input_tokens + self.output_tokens >= self.limits.max_tokens:
            raise LimitExceeded(f"token limit {self.limits.max_tokens} reached")
        if self.cost_usd >= self.limits.max_cost_usd:
            raise LimitExceeded(f"cost limit ${self.limits.max_cost_usd:.2f} reached")
