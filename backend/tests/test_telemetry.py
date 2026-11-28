"""Opt-in reporting and community presets, against a scripted fake API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tini import community, launcher, presets, telemetry

quiet = lambda m: None


@pytest.fixture
def fake_api():
    """HTTP server that answers with whatever the test queues up."""
    state = {"replies": [], "requests": []}

    class H(BaseHTTPRequestHandler):
        def _handle(self):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            state["requests"].append((self.command, self.path, body))
            code, data = state["replies"].pop(0) if state["replies"] else (200, {})
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _handle

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_address[1]}"
    yield state
    server.shutdown()


def _queue_one(env, game="hades", code=1):
    log = env.tmp / "g.log"
    log.write_text("wine: Unhandled page fault\nC:\\users\\jdoe\\x /Users/jdoe/Games\n")
    skeleton = {"game_id": game, "chip": "apple-m2", "macos": "15", "wine": "9.0",
                "dxvk_version": "2.6.2", "config": telemetry.shareable_config(presets.get(game))}
    return telemetry.queue(telemetry.build_report(skeleton, code, 3, log))


def test_off_by_default_and_https_only():
    assert not telemetry.enabled({})
    assert not telemetry.enabled({"telemetry": True})
    assert not telemetry.enabled({"telemetry": True, "api_url": "http://example.com"})
    assert telemetry.enabled({"telemetry": True, "api_url": "https://x.execute-api.us-east-1.amazonaws.com"})


def test_report_contains_no_personal_details(env):
    path = _queue_one(env)
    report = json.loads(path.read_text())["report"]
    text = json.dumps(report)
    assert "jdoe" not in text and str(env.tmp) not in text
    assert report["outcome"] == "crash"
    assert set(report) == {"schema", "report_id", "install_id", "game_id", "chip", "macos", "wine",
                           "dxvk_version", "config", "outcome", "exit_code", "duration_s", "log_tail"}


@pytest.mark.parametrize("info,chip", [
    ({"os": "Darwin", "cpu": "Apple M2 Pro"}, "apple-m2"),
    ({"os": "Darwin", "cpu": "Apple M4 Max"}, "apple-m4"),
    ({"os": "Darwin", "cpu": "Intel(R) Core(TM) i9-9980HK"}, "intel-x86"),
    ({"os": "Linux", "cpu": "AMD Ryzen 9"}, "other"),
])
def test_chip_family(info, chip):
    assert telemetry.chip_family(info) == chip


def test_outcomes(monkeypatch):
    assert telemetry.outcome_for(0, 600) == "success"
    assert telemetry.outcome_for(0, 10) == "short_exit"
    assert telemetry.outcome_for(5, 600) == "crash"
    assert telemetry.outcome_for(-11, 600) == "crash"  # killed by a signal


def test_flush_sends_and_saves_diagnosis(env, fake_api):
    _queue_one(env)
    diag = {"pattern": "page_fault", "title": "Unhandled crash", "suggestion": "try wined3d"}
    fake_api["replies"].append((200, {"diagnosis": diag}))
    settings = {"telemetry": True, "api_url": fake_api["url"]}
    assert telemetry.flush(settings) == {"sent": 1, "dropped": 0, "waiting": 0}
    assert telemetry.last("hades")["diagnosis"]["pattern"] == "page_fault"
    assert fake_api["requests"][0][1] == "/v1/reports"


def test_server_errors_are_retried_with_backoff(env, fake_api):
    path = _queue_one(env)
    settings = {"telemetry": True, "api_url": fake_api["url"]}
    fake_api["replies"].append((503, {}))
    assert telemetry.flush(settings, now=1000)["waiting"] == 1
    entry = json.loads(path.read_text())
    assert entry["attempts"] == 1 and 1000 <= entry["next_attempt"] <= 1000 + 120
    # Not due yet: no request is made.
    before = len(fake_api["requests"])
    telemetry.flush(settings, now=1000)
    assert len(fake_api["requests"]) == before
    # Due: sent with the same report_id, so the service can de-duplicate.
    fake_api["replies"].append((200, {}))
    assert telemetry.flush(settings, now=10_000)["sent"] == 1
    ids = {r[2]["report_id"] for r in fake_api["requests"]}
    assert len(ids) == 1


def test_rejected_reports_are_dropped_not_retried(env, fake_api):
    _queue_one(env)
    fake_api["replies"].append((400, {"error": "bad"}))
    settings = {"telemetry": True, "api_url": fake_api["url"]}
    assert telemetry.flush(settings)["dropped"] == 1
    assert list(telemetry.outbox_dir().glob("*.json")) == []


def test_nothing_sent_after_switching_off(env, fake_api):
    _queue_one(env)
    assert telemetry.flush({"telemetry": False, "api_url": fake_api["url"]})["sent"] == 0
    assert fake_api["requests"] == []


def test_offline_keeps_report(env):
    _queue_one(env)
    settings = {"telemetry": True, "api_url": "http://127.0.0.1:9"}  # nothing listens
    assert telemetry.flush(settings)["waiting"] == 1


def test_gives_up_after_max_attempts(env, fake_api):
    path = _queue_one(env)
    entry = json.loads(path.read_text())
    entry["attempts"] = telemetry.MAX_ATTEMPTS
    path.write_text(json.dumps(entry))
    assert telemetry.flush({"telemetry": True, "api_url": fake_api["url"]})["dropped"] == 1


def test_forget_rotates_install_id(env):
    first = telemetry.install_id()
    _queue_one(env)
    out = telemetry.forget()
    assert out["removed_reports"] == 1 and out["install_id"] != first


def test_community_preset_applied_on_first_launch_then_cached(env, fake_api):
    remote = {"windows_version": "win7", "arch": "win64", "dxvk": False,
              "dll_overrides": {}, "env": {"DXVK_ASYNC": "1"}}
    fake_api["replies"].append((200, {"basis": "apple-m2", "config": remote, "score": 0.8,
                                      "successes": 20, "crashes": 1}))
    settings = {"community_presets": True, "api_url": fake_api["url"]}
    p, info = community.resolve(presets.get("hades"), settings, "apple-m2", log=quiet)
    assert p.windows_version == "win7" and not p.dxvk and info["successes"] == 20
    assert fake_api["requests"][0][1] == "/v1/presets/hades?chip=apple-m2"
    # Second launch uses the cache: no new request.
    community.resolve(presets.get("hades"), settings, "apple-m2", log=quiet)
    assert len(fake_api["requests"]) == 1


@pytest.mark.parametrize("bad", [
    {"env": {"DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib"}},
    {"env": {"WINEDLLPATH": "/tmp"}},
    {"env": {"PROCESSOR_IDENTIFIER": "Intel"}},
    {"arch": "win32"},
    {"windows_version": "win95"},
])
def test_unsafe_community_presets_are_ignored(env, bad):
    remote = {"windows_version": "win10", "arch": "win64", "dxvk": True,
              "dll_overrides": {}, "env": {}, **bad}
    assert community.apply(presets.get("hades"), remote) is None


def test_user_override_beats_community(env, fake_api):
    env.tini_home.mkdir(parents=True, exist_ok=True)
    (env.tini_home / "games.json").write_text(json.dumps({"games": [{"id": "hades", "windows_version": "win81"}]}))
    settings = {"community_presets": True, "api_url": fake_api["url"]}
    p, info = community.resolve(presets.get("hades"), settings, "apple-m2", log=quiet)
    assert info is None and p.windows_version == "win81" and fake_api["requests"] == []


def test_unreachable_service_falls_back_to_bundled(env):
    settings = {"community_presets": True, "api_url": "http://127.0.0.1:9"}
    p, info = community.resolve(presets.get("hades"), settings, "apple-m2", log=quiet)
    assert info is None and p == presets.get("hades")


def test_launch_without_opt_in_never_touches_network(env, game_exe, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used without opt-in")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    res = launcher.launch(presets.get("hades"), game_exe, {}, dry_run=True, log=quiet)
    assert res["community"] is None and res["reporting"] is False


def _pending(env, sig="0123456789abcdef"):
    telemetry.save_last("hades", {"outcome": "crash", "uploaded": True, "diagnosis": {
        "pattern": "unknown", "title": "Unknown cause", "suggestion": "",
        "ai": {"status": "pending", "signature": sig}}})


def test_pending_ai_diagnosis_is_fetched_once_ready(env, fake_api):
    _pending(env)
    settings = {"telemetry": True, "api_url": fake_api["url"]}
    fake_api["replies"].append((200, {"status": "done", "signature": "0123456789abcdef",
                                      "cause": "stack corrupted", "fix": "try win7",
                                      "try_preset": None, "confidence": "low"}))
    ai = telemetry.refresh_ai(settings, "hades")["diagnosis"]["ai"]
    assert ai["status"] == "done" and ai["fix"] == "try win7"
    assert fake_api["requests"][0][:2] == ("GET", "/v1/diagnoses/0123456789abcdef")
    telemetry.refresh_ai(settings, "hades")  # done: no second request
    assert len(fake_api["requests"]) == 1
    assert telemetry.last("hades")["diagnosis"]["ai"]["status"] == "done"


def test_pending_ai_diagnosis_waits_between_checks(env, fake_api):
    _pending(env)
    settings = {"telemetry": True, "api_url": fake_api["url"]}
    fake_api["replies"].append((200, {"status": "pending", "signature": "0123456789abcdef"}))
    telemetry.refresh_ai(settings, "hades", now=1000)
    telemetry.refresh_ai(settings, "hades", now=1030)  # under a minute: no request
    assert len(fake_api["requests"]) == 1
    fake_api["replies"].append((404, {}))
    ai = telemetry.refresh_ai(settings, "hades", now=1100)["diagnosis"]["ai"]
    assert ai["status"] == "unavailable"


def test_ai_check_needs_opt_in_and_a_sane_signature(env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    _pending(env)
    assert telemetry.refresh_ai({"telemetry": False}, "hades")["diagnosis"]["ai"]["status"] == "pending"
    _pending(env, sig="../../x")
    telemetry.refresh_ai({"telemetry": True, "api_url": "https://example.com"}, "hades")
