import pytest

from compat import rules
from compat.scrub import scrub

from .samples import report


def test_valid_report_passes():
    out = rules.validate_report(report())
    assert out["config"]["env"] == {"DXVK_ASYNC": "1"}


@pytest.mark.parametrize("change", [
    {"schema": 2},
    {"report_id": "not-a-uuid"},
    {"game_id": "Skyrim SE"},
    {"chip": "apple-m2-pro-max-serial-123"},
    {"outcome": "great"},
    {"exit_code": "1"},
    {"duration_s": True},
    {"username": "jdoe"},
    {"log_tail": "x" * 40_000},
])
def test_bad_fields_rejected(change):
    with pytest.raises(rules.Invalid):
        rules.validate_report(report(**change))


@pytest.mark.parametrize("key", [
    "DYLD_INSERT_LIBRARIES", "WINEDLLPATH", "WINEPREFIX", "LD_PRELOAD", "PATH",
    "DXVK_CONFIG_FILE", "DXVK_LOG_PATH", "PROCESSOR_IDENTIFIER",
])
def test_dangerous_env_keys_rejected(key):
    cfg = {**report()["config"], "env": {key: "x"}}
    with pytest.raises(rules.Invalid):
        rules.validate_config(cfg)


def test_allowed_env_keys():
    for key in ("DXVK_ASYNC", "DXVK_HUD", "MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS", "WINEESYNC"):
        assert rules.env_key_allowed(key)


def test_scrub_removes_personal_details():
    text = ("err:module:import_dll Library MSVCP140.dll (needed by L\"C:\\\\users\\\\jdoe\\\\Desktop\\\\g.exe\")\n"
            "Z:\\Users\\jdoe\\Games\\x.exe  /Users/jdoe/Library/Logs  /home/dev/wine\n"
            "contact jdoe.p@example.com from 192.168.1.20 mac a4:83:e7:01:02:03\n"
            "C:/users/JDOE/AppData")
    out = scrub(text)
    for leaked in ("jdoe", "JDOE", "dev/", "example.com", "192.168", "a4:83"):
        assert leaked not in out
    assert "MSVCP140.dll" in out and "/Users/~/Library/Logs" in out
