"""The whole loop on one machine: the real launcher code launches a fake
game through a fake wine, the watcher queues a report, it is uploaded to
the real Lambda handlers (moto behind them), and a second install then
gets the winning settings as its community preset."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import local_server

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

from tini import community, launcher, presets, telemetry  # noqa: E402


@pytest.fixture
def api(aws):
    server = local_server.serve(0)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TINI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("TINI_WINE", str(BACKEND / "tests" / "fake_wine.py"))
    monkeypatch.setenv("FAKE_WINE_LOG", str(tmp_path / "wine.log"))
    monkeypatch.setenv("LOCAL_SERVER_QUIET", "1")
    monkeypatch.delenv("TINI_HELPER", raising=False)
    exe = tmp_path / "game" / "Game.exe"
    exe.parent.mkdir()
    exe.write_bytes((REPO / "dxvk" / "x64" / "dxgi.dll").read_bytes())
    return exe


def wait_for(predicate, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return False


def test_launch_report_diagnose_and_share(api, home, aws, monkeypatch):
    settings = {"telemetry": True, "community_presets": True, "api_url": api}

    # 1. A real launch through the watcher. fake_wine exits 0 straight away,
    #    so with a 0 s threshold this counts as a success.
    monkeypatch.setenv("TINI_SUCCESS_AFTER_S", "0")
    res = launcher.launch(presets.get("skyrim-se"), home, settings, log=lambda m: None)
    assert res["reporting"] and res["watcher_pid"]
    assert wait_for(lambda: (telemetry.last("skyrim-se") or {}).get("uploaded"))
    objects = aws.s3.list_objects_v2(Bucket="reports").get("Contents", [])
    assert len(objects) == 1

    # 2. More installs report: one config works, another crashes with a
    #    DXVK device error and gets a diagnosis back.
    base = telemetry.shareable_config(presets.get("skyrim-se"))
    wined3d = {**base, "dxvk": False, "env": {}}
    skeleton = {"game_id": "skyrim-se", "chip": "apple-m2", "macos": "15", "wine": "9.0",
                "dxvk_version": "2.6.2"}
    log = Path(os.environ["TINI_HOME"]) / "fake.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("err:   DxvkInstance: Failed to create device\n")
    for _ in range(3):
        telemetry.queue(telemetry.build_report({**skeleton, "config": base}, 1, 5, log))
    log.write_text("all good\n")
    for _ in range(6):
        telemetry.queue(telemetry.build_report({**skeleton, "config": wined3d}, 0, 900, log))
    stats = telemetry.flush(settings)
    assert stats == {"sent": 9, "dropped": 0, "waiting": 0}

    # 3. A new install on an M2 asks for skyrim-se and gets the wined3d config.
    #    (Step 1's launch cached "no data yet"; a new install has no cache.)
    assert community.cached("skyrim-se")["config"] is None
    community.clear("skyrim-se")
    preset, info = community.resolve(presets.get("skyrim-se"), settings, "apple-m2",
                                     log=lambda m: None)
    assert info["basis"] == "apple-m2" and info["successes"] == 6
    assert preset.dxvk is False and preset.id == "skyrim-se"
    assert community.cached("skyrim-se")["config"]["dxvk"] is False


def test_crash_diagnosis_reaches_the_launcher(api, home, monkeypatch):
    settings = {"telemetry": True, "api_url": api}
    log = Path(os.environ["TINI_HOME"]) / "crash.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("err:module:import_dll Library VCRUNTIME140_1.dll (which is needed by "
                   "L\"C:\\\\users\\\\jdoe\\\\x.exe\") not found\n")
    skeleton = {"game_id": "hades", "chip": "apple-m1", "macos": "14", "wine": "9.0",
                "dxvk_version": "2.6.2", "config": telemetry.shareable_config(presets.get("hades"))}
    telemetry.queue(telemetry.build_report(skeleton, 3, 2, log))
    telemetry.flush(settings)
    last = telemetry.last("hades")
    assert last["outcome"] == "crash" and last["diagnosis"]["pattern"] == "missing_dll"


def test_local_server_script_runs():
    """The demo server starts and answers (separate process, its own moto)."""
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(REPO / "cloud" / "local_server.py"), str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        import urllib.request

        def up():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/presets/hades?chip=apple-m1",
                                            timeout=1) as r:
                    return json.loads(r.read())["config"] is None
            except OSError:
                return False
        assert wait_for(up, timeout=30)
    finally:
        proc.terminate()
        proc.wait(timeout=10)
