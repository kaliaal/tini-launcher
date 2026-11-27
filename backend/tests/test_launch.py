import json

import pytest

from tini import cli, launcher, prefix, presets
from tini.wine import Wine

quiet = lambda m: None


def test_configure_runs_once_then_skips(env):
    p = presets.get("skyrim-se")
    wine = Wine(prefix.prefix_path(p.prefix_name), p.arch)
    first = prefix.configure(wine, p, log=quiet)
    assert {"windows_version", "dpi", "overrides", "dxvk"} <= set(first)
    calls = [c["args"] for c in env.calls()]
    assert ["wineboot", "-u"] in calls
    assert ["winecfg", "-v", "win10"] in calls
    env.reset_calls()
    assert prefix.configure(wine, p, log=quiet) == {}
    assert env.calls() == []


def test_second_game_in_shared_prefix_only_changes_diff(env):
    a, b = presets.get("hades"), presets.get("disco-elysium")
    wine = Wine(prefix.prefix_path(a.prefix_name), a.arch)
    prefix.configure(wine, a, log=quiet)
    env.reset_calls()
    prefix.configure(wine, b, log=quiet)
    assert not any(c["args"][0] == "wineboot" for c in env.calls())


def test_build_env():
    p = presets.get("skyrim-se")
    wine = Wine(prefix.prefix_path(p.prefix_name), p.arch, dry_run=True)
    e = launcher.build_env(p, wine, {"dxvk_hud": "fps"})
    assert e["WINEPREFIX"].endswith("shared-win64")
    assert "d3d11=n,b" in e["WINEDLLOVERRIDES"]
    assert e["DXVK_HUD"] == "fps" and e["DXVK_ASYNC"] == "1"
    assert not any(k.startswith("PROCESSOR_") for k in e)


def test_launch_and_wait(env, game_exe):
    res = launcher.launch(presets.get("generic-dx11"), game_exe, wait=True, log=quiet)
    assert res["exit_code"] == 0
    last = env.calls()[-1]
    assert last["args"] == [str(game_exe)]
    assert "dxgi=n,b" in last["WINEDLLOVERRIDES"]


def test_launch_rejects_64bit_exe_in_32bit_preset(env, game_exe):
    with pytest.raises(launcher.LaunchError, match="64-bit"):
        launcher.launch(presets.get("fallout-nv"), game_exe, log=quiet)


def test_32bit_exe_runs_in_32bit_prefix(env, game_exe32):
    res = launcher.launch(presets.get("fallout-nv"), game_exe32, wait=True, log=quiet)
    assert res["prefix"].endswith("shared-win32")
    assert env.calls()[-1]["WINEARCH"] == "win32"


def test_launch_rejects_missing_and_non_exe(env, tmp_path):
    with pytest.raises(launcher.LaunchError):
        launcher.launch(presets.get("generic-dx11"), tmp_path / "nope.exe", log=quiet)
    txt = tmp_path / "readme.txt"
    txt.write_text("hi")
    with pytest.raises(launcher.LaunchError):
        launcher.launch(presets.get("generic-dx11"), txt, log=quiet)


def test_cli_json_stream(env, game_exe, capsys):
    rc = cli.main(["--json", "launch", "hades", str(game_exe), "--wait"])
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines()]
    assert rc == 0
    assert lines[-1]["type"] == "result" and lines[-1]["data"]["exit_code"] == 0
    assert any(l["type"] == "log" for l in lines)


def test_cli_refuses_unsupported(env, game_exe, capsys):
    rc = cli.main(["--json", "launch", "valorant", str(game_exe)])
    out = json.loads(capsys.readouterr().out.strip())
    assert rc == 1 and out["type"] == "error" and "not supported" in out["message"]


def test_prefix_delete_stays_inside_root(env):
    assert prefix.delete("../../etc") is False
    p = presets.get("hades")
    prefix.configure(Wine(prefix.prefix_path(p.prefix_name), p.arch), p, log=quiet)
    assert prefix.delete("shared-win64") is True
