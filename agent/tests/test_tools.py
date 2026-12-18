"""Tests for the three tools. No API calls."""

import json

from crash_agent import tools


# --- match_known_patterns --------------------------------------------------

def test_known_pattern_is_matched():
    out = tools.match_known_patterns("Bad CPU type in executable")
    assert out["pattern"] == "rosetta_missing"
    assert "softwareupdate" in out["suggestion"]


def test_missing_dll_names_the_dll_and_lists_other_matches():
    log = ("err:module:import_dll Library VCRUNTIME140.dll (needed by game.exe) not found\n"
           "wine: Unhandled page fault on read access to 0000000000000000")
    out = tools.match_known_patterns(log)
    assert out["pattern"] == "missing_dll"
    assert "vcruntime140.dll" in out["suggestion"]
    assert "page_fault" in out["also_matched"]


def test_unrecognised_log_is_unknown():
    out = tools.match_known_patterns("fixme:something harmless\nall good")
    assert out["pattern"] == "unknown"
    assert out["also_matched"] == []


# --- get_game_preset -------------------------------------------------------

def test_preset_by_partial_name():
    out = tools.get_game_preset("witcher 3")
    assert out["found"] and out["supported"]
    assert out["preset"]["id"] == "witcher-3"
    assert out["preset"]["arch"] == "win64"


def test_preset_by_id():
    assert tools.get_game_preset("generic-dx9")["preset"]["graphics_api"] == "d3d9"


def test_unsupported_game_says_why():
    out = tools.get_game_preset("Valorant")
    assert out["found"] and not out["supported"]
    assert "Vanguard" in out["reason"]


def test_ambiguous_name_lists_candidates():
    out = tools.get_game_preset("Grand Theft Auto")
    assert not out["found"]
    assert len(out["candidates"]) > 1


def test_unknown_game_suggests_default():
    out = tools.get_game_preset("Definitely Not A Real Game 9000")
    assert not out["found"]
    assert out["default_preset"] == "generic-dx11"


# --- search_fix_notes ------------------------------------------------------

def test_fix_notes_keyword_match():
    out = tools.search_fix_notes("d3dcompiler_47")
    assert out["matches"][0]["id"] == "d3dcompiler"


def test_fix_notes_is_case_insensitive():
    assert tools.search_fix_notes("ESYNC")["matches"][0]["id"] == "esync"


def test_fix_notes_caps_results_and_rejects_tiny_keywords():
    assert len(tools.search_fix_notes("dll")["matches"]) <= tools.MAX_FIX_RESULTS
    assert tools.search_fix_notes("a")["matches"] == []


def test_fix_notes_no_match():
    assert tools.search_fix_notes("zzzz-not-a-thing")["matches"] == []


def test_fix_notes_file_is_well_formed():
    for note in tools._load_fix_notes():
        assert {"id", "keywords", "problem", "fix"} <= set(note)
        assert all(kw == kw.lower() for kw in note["keywords"])


# --- run_tool dispatcher ---------------------------------------------------

def test_run_tool_uses_the_runs_log_not_claudes_input():
    text, is_error = tools.run_tool("match_known_patterns", {}, "Bad CPU type in executable")
    assert not is_error
    assert json.loads(text)["pattern"] == "rosetta_missing"


def test_run_tool_unknown_tool_is_an_error_not_a_crash():
    text, is_error = tools.run_tool("rm_rf", {}, "")
    assert is_error and "unknown tool" in text


def test_run_tool_bad_input_is_an_error_not_a_crash():
    text, is_error = tools.run_tool("get_game_preset", {}, "")
    assert is_error and "bad input" in text


def test_every_schema_is_strict_and_closed():
    for schema in tools.TOOL_SCHEMAS:
        assert schema["strict"] is True
        assert schema["input_schema"]["additionalProperties"] is False
