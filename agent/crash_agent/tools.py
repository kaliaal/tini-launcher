"""The three tools the agent can call.

Each tool is a plain Python function that returns a JSON-friendly dict.
Nothing here talks to Claude; the agent loop (agent.py) decides when to
call them and sends the results back. Keeping the tools plain means they
are easy to unit test and reuse.

TOOL_SCHEMAS is what Claude sees: a name, a description of when to use the
tool, and a JSON schema for its input. run_tool() is the dispatcher the
loop uses to turn Claude's tool_use request into a function call.
"""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

from ._repo import classifier, presets

FIX_NOTES_PATH = Path(__file__).parent / "data" / "fix_notes.json"
MAX_FIX_RESULTS = 3

# The other patterns the log also matches, not just the first one. The
# classifier stops at the first match (more specific patterns come first),
# but the agent benefits from seeing every signal in the log.
_ALL_PATTERNS = [(p.name, [re.compile(r, re.IGNORECASE) for r in p.regexes])
                 for p in classifier.PATTERNS]


# --------------------------------------------------------------------------
# Tool 1: the existing rule-based classifier
# --------------------------------------------------------------------------

def match_known_patterns(log_text: str) -> dict:
    """Run tini's 11 regex crash patterns over the log.

    Returns the classifier's first match (pattern, title, suggestion,
    try_preset, evidence) plus every other pattern that also matched.
    """
    result = classifier.classify(log_text)
    result["also_matched"] = [
        name for name, regexes in _ALL_PATTERNS
        if name != result["pattern"] and any(rx.search(log_text) for rx in regexes)
    ]
    return result


# --------------------------------------------------------------------------
# Tool 2: the preset library
# --------------------------------------------------------------------------

def _norm(text: str) -> str:
    """'The Witcher 3: Wild Hunt' -> 'thewitcher3wildhunt' for loose matching."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def get_game_preset(game_name: str) -> dict:
    """Look up the current preset for a game by id or (part of) its name.

    Unsupported titles (kernel anti-cheat) come back with supported=False
    and the reason, so the agent can say so instead of suggesting fixes.
    """
    wanted = _norm(game_name)
    if not wanted:
        return {"found": False, "message": "empty game name"}

    for entry in presets.load_unsupported().values():
        if wanted in (_norm(entry["id"]), _norm(entry["name"])):
            return {"found": True, "supported": False, "id": entry["id"],
                    "name": entry["name"], "reason": entry["reason"]}

    library = presets.load_library()
    exact = [p for p in library.values() if wanted in (_norm(p.id), _norm(p.name))]
    partial = [p for p in library.values() if wanted in _norm(p.name)]
    matches = exact or partial

    if len(matches) == 1:
        return {"found": True, "supported": True, "preset": dataclasses.asdict(matches[0])}
    if len(matches) > 1:
        return {"found": False, "message": "several presets match; ask with a fuller name",
                "candidates": sorted(p.name for p in matches)[:10]}
    return {"found": False, "message": f"no preset for {game_name!r}",
            "default_preset": "generic-dx11"}


# --------------------------------------------------------------------------
# Tool 3: the fix-notes file
# --------------------------------------------------------------------------

def _load_fix_notes() -> list[dict]:
    with open(FIX_NOTES_PATH, encoding="utf-8") as f:
        return json.load(f)["fixes"]


def search_fix_notes(error_keyword: str) -> dict:
    """Find fix notes whose keywords or problem text contain the keyword.

    Matching is case-insensitive. A keyword match ranks above a match in
    the problem text. At most MAX_FIX_RESULTS notes come back.
    """
    needle = error_keyword.strip().lower()
    if len(needle) < 3:
        return {"matches": [], "message": "keyword too short; use at least 3 characters"}

    scored = []
    for note in _load_fix_notes():
        if any(needle in kw or kw in needle for kw in note["keywords"]):
            scored.append((2, note))
        elif needle in note["problem"].lower():
            scored.append((1, note))
    scored.sort(key=lambda pair: -pair[0])  # stable: keeps file order within a score
    matches = [{k: n[k] for k in ("id", "problem", "fix")} for _, n in scored[:MAX_FIX_RESULTS]]
    return {"matches": matches}


# --------------------------------------------------------------------------
# What Claude sees, and the dispatcher the loop calls
# --------------------------------------------------------------------------

TOOL_SCHEMAS = [
    {
        "name": "match_known_patterns",
        "description": (
            "Run tini launcher's rule-based classifier (11 regex crash patterns) over "
            "this run's crash log. Takes no input: it always reads the log you were "
            "given. Returns the first matching pattern, its suggested fix, the line "
            "that matched, and any other patterns that also matched. Call this first."
        ),
        "strict": True,
        "input_schema": {"type": "object", "properties": {}, "required": [],
                         "additionalProperties": False},
    },
    {
        "name": "get_game_preset",
        "description": (
            "Look up tini launcher's current compatibility preset for a game: Windows "
            "version, 32/64-bit prefix, whether DXVK is on, DLL overrides, env vars. "
            "Also says if the game is unsupported (kernel anti-cheat). Use it when the "
            "log or the user names the game."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"game_name": {"type": "string",
                                         "description": "Game title or preset id"}},
            "required": ["game_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_fix_notes",
        "description": (
            "Search the local fix notes for a keyword from the log, such as a DLL name "
            "('d3dcompiler_47'), an error code ('VK_ERROR_FEATURE_NOT_PRESENT') or a "
            "topic ('esync'). Returns up to 3 known problems with their fixes."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"error_keyword": {"type": "string"}},
            "required": ["error_keyword"],
            "additionalProperties": False,
        },
    },
]

TOOL_NAMES = tuple(t["name"] for t in TOOL_SCHEMAS)


def run_tool(name: str, tool_input: dict, log_text: str) -> tuple[str, bool]:
    """Run one tool call from Claude. Returns (JSON result text, is_error).

    log_text is the already-scrubbed log for this run. match_known_patterns
    gets it from here rather than from Claude, so Claude never has to copy
    the log back (that would cost output tokens and could alter it).
    Errors are returned to Claude as text, not raised, so one bad call
    doesn't end the run.
    """
    try:
        if name == "match_known_patterns":
            result = match_known_patterns(log_text)
        elif name == "get_game_preset":
            result = get_game_preset(str(tool_input["game_name"]))
        elif name == "search_fix_notes":
            result = search_fix_notes(str(tool_input["error_keyword"]))
        else:
            return json.dumps({"error": f"unknown tool {name!r}"}), True
    except (KeyError, TypeError) as exc:
        return json.dumps({"error": f"bad input for {name}: {exc}"}), True
    except Exception as exc:  # a bug in a tool shouldn't crash the whole run
        return json.dumps({"error": f"{name} failed: {type(exc).__name__}"}), True
    return json.dumps(result), False
