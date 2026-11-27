import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

NATIVE = Path(__file__).resolve().parents[2] / "native"
HELPER = NATIVE / "build" / "tini-helper"

pytestmark = pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler")


@pytest.fixture(scope="module")
def helper():
    subprocess.run(["make", "-C", str(NATIVE)], check=True, capture_output=True)
    return str(HELPER)


def test_info_is_json(helper):
    data = json.loads(subprocess.run([helper, "info"], capture_output=True, text=True).stdout)
    assert {"os", "machine", "cpu", "cpu_count", "rosetta", "nofile_soft"} <= set(data)


def test_launch_detaches_and_logs(helper, tmp_path):
    log = tmp_path / "out.log"
    out = subprocess.run([helper, "launch", "--log", str(log), "--cwd", str(tmp_path), "--",
                          "sh", "-c", "pwd; ulimit -n"], capture_output=True, text=True)
    assert out.returncode == 0 and json.loads(out.stdout)["pid"] > 0
    for _ in range(50):
        if log.exists() and len(log.read_text().splitlines()) >= 2:
            break
        time.sleep(0.05)
    cwd, nofile = log.read_text().split()
    assert Path(cwd).resolve() == tmp_path.resolve()
    assert int(nofile) >= 256


def test_launch_reports_exec_failure(helper):
    out = subprocess.run([helper, "launch", "--", "/definitely/not/here"],
                         capture_output=True, text=True)
    assert out.returncode == 1 and "No such file" in out.stderr
