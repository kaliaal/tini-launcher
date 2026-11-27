import json
import shutil
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated TINI_HOME and a fake wine that logs its calls."""
    home = tmp_path / "home"
    log = tmp_path / "wine.log"
    log.touch()
    monkeypatch.setenv("TINI_HOME", str(home))
    monkeypatch.setenv("TINI_WINE", str(Path(__file__).with_name("fake_wine.py")))
    monkeypatch.setenv("FAKE_WINE_LOG", str(log))
    monkeypatch.delenv("TINI_HELPER", raising=False)

    class Env:
        tini_home = home
        tmp = tmp_path

        def calls(self):
            return [json.loads(l) for l in log.read_text().splitlines() if l.strip()]

        def reset_calls(self):
            log.write_text("")

    return Env()


@pytest.fixture
def game_exe(tmp_path):
    """A real 64-bit PE file to 'launch': reuse one of the DXVK DLLs."""
    exe = tmp_path / "game" / "Game.exe"
    exe.parent.mkdir()
    shutil.copy(REPO / "dxvk" / "x64" / "dxgi.dll", exe)
    return exe


@pytest.fixture
def game_exe32(tmp_path):
    exe = tmp_path / "game32" / "Game.exe"
    exe.parent.mkdir()
    shutil.copy(REPO / "dxvk" / "x32" / "dxgi.dll", exe)
    return exe
