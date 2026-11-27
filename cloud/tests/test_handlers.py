import json

from compat import handlers

from .samples import LOGS, report


def post(body):
    return handlers.ingest({"body": json.dumps(body)})


def get(game, chip="apple-m2"):
    res = handlers.presets({"pathParameters": {"game": game},
                            "queryStringParameters": {"chip": chip}})
    return res["statusCode"], json.loads(res["body"])


def test_ingest_counts_and_stores(aws):
    body = report(outcome="crash", exit_code=3, duration_s=4,
                  log_tail=LOGS["dxvk_device"] + "Z:\\Users\\jdoe\\Games\n")
    res = post(body)
    assert res["statusCode"] == 200
    out = json.loads(res["body"])
    assert out["diagnosis"]["pattern"] == "dxvk_device"
    assert out["diagnosis"]["try_preset"] == "generic-wined3d"

    key = {"pk": {"S": "GAME#skyrim-se"}, "sk": {"S": f"CHIP#apple-m2#CFG#{out['config_hash']}"}}
    item = aws.ddb.get_item(TableName="compat", Key=key)["Item"]
    assert item["crashes"]["N"] == "1" and item["pattern_dxvk_device"]["N"] == "1"
    key["sk"]["S"] = f"CHIP#all#CFG#{out['config_hash']}"
    assert aws.ddb.get_item(TableName="compat", Key=key)["Item"]["crashes"]["N"] == "1"

    obj = aws.s3.get_object(Bucket="reports", Key=f"reports/{body['report_id']}.json")
    stored = json.loads(obj["Body"].read())
    assert "install_id" not in stored and "jdoe" not in json.dumps(stored)


def test_retry_is_counted_once(aws):
    body = report()
    first, second = post(body), post(body)
    assert json.loads(first["body"])["duplicate"] is False
    assert json.loads(second["body"])["duplicate"] is True
    cfg = json.loads(first["body"])["config_hash"]
    item = aws.ddb.get_item(TableName="compat", Key={
        "pk": {"S": "GAME#skyrim-se"}, "sk": {"S": f"CHIP#apple-m2#CFG#{cfg}"}})["Item"]
    assert item["successes"]["N"] == "1"


def test_daily_cap_per_install(aws, monkeypatch):
    monkeypatch.setenv("REPORTS_PER_INSTALL_PER_DAY", "3")
    codes = [post(report())["statusCode"] for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_bad_and_oversized_bodies(aws):
    assert handlers.ingest({"body": "{not json"})["statusCode"] == 400
    assert post(report(chip="m2"))["statusCode"] == 400
    huge = json.dumps(report()) + " " * 70_000
    assert handlers.ingest({"body": huge})["statusCode"] == 413


def test_success_has_no_diagnosis(aws):
    out = json.loads(post(report())["body"])
    assert out["diagnosis"] is None


def test_presets_pick_best_config_for_chip(aws):
    good = report()["config"]
    bad = {**good, "dxvk": False}
    for _ in range(8):
        post(report(config=good))
    post(report(config=good, outcome="crash", exit_code=1, log_tail=LOGS["page_fault"]))
    for _ in range(5):
        post(report(config=bad, outcome="crash", exit_code=1))
    code, body = get("skyrim-se")
    assert code == 200 and body["basis"] == "apple-m2"
    assert body["config"] == good and body["successes"] == 8 and body["crashes"] == 1


def test_presets_fall_back_to_all_chips_then_nothing(aws):
    for _ in range(5):
        post(report(chip="apple-m1"))
    code, body = get("skyrim-se", chip="apple-m3")
    assert body["basis"] == "all"
    code, body = get("hades", chip="apple-m3")
    assert code == 200 and body["config"] is None


def test_presets_rejects_bad_input(aws):
    assert get("../etc")[0] == 400
    assert get("skyrim-se", chip="GPU")[0] == 400
