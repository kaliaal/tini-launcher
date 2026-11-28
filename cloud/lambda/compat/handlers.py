"""API Gateway (HTTP API, payload v2) handlers.

Table layout (one table, see docs/adr/0002-dynamodb-key-design.md):

    pk                     sk                              what
    GAME#<game>            CHIP#<chip>#CFG#<hash>          counters for one config on one chip
    GAME#<game>            CHIP#all#CFG#<hash>             same counters across every chip
    REPORT#<report id>     REPORT                          marks a report as counted (TTL 7 days)
    RATE#<install hash>    DAY#<yyyy-mm-dd>                reports from one install today (TTL 2 days)
    DIAG#<crash signature> DIAG                            AI diagnosis cache (only with aiDiagnosis on)
    AIQUOTA#all            DAY#<yyyy-mm-dd>                model calls made today (TTL 2 days)
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import re
import time

import boto3
from botocore.exceptions import ClientError

from . import classifier, rules, scoring, signature
from .scrub import scrub

REPORT_TTL_S = 7 * 24 * 3600
RATE_TTL_S = 2 * 24 * 3600
# A "pending" marker stops a burst of identical crashes from queueing one
# model call each. If the worker never finishes (queue down, DLQ), the
# marker expires and the next crash with that signature tries again.
DIAG_PENDING_TTL_S = 6 * 3600
SIGNATURE_RE = re.compile(r"^[0-9a-f]{16}$")

_clients: dict = {}


def _ddb():
    if "ddb" not in _clients:
        _clients["ddb"] = boto3.client("dynamodb")
    return _clients["ddb"]


def _s3():
    if "s3" not in _clients:
        _clients["s3"] = boto3.client("s3")
    return _clients["s3"]


def _sqs():
    if "sqs" not in _clients:
        _clients["sqs"] = boto3.client("sqs")
    return _clients["sqs"]


def ai_enabled() -> bool:
    return os.environ.get("AI_DIAGNOSIS") == "on" and bool(os.environ.get("DIAGNOSE_QUEUE_URL"))


def _table() -> str:
    return os.environ["TABLE_NAME"]


def _response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(body)}


def config_hash(config: dict) -> str:
    """Stable id for a set of game settings. Computed here, never taken from
    the client, so two clients with the same settings always share a row."""
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


def install_hash(install_id: str) -> str:
    # The install id is a random UUID the launcher generated, so it already
    # says nothing about the person. Hashing it means the stored logs can't
    # be matched back to the id file on someone's Mac.
    return hashlib.sha256(install_id.encode()).hexdigest()[:16]


def _metric(outcome: str, pattern: str | None, ai_status: str | None = None) -> None:
    """CloudWatch Embedded Metric Format: a log line that CloudWatch turns
    into a metric, with no PutMetricData call. Only Outcome is a dimension
    (3 metrics); the crash pattern is a plain field, counted on the
    dashboard with Logs Insights so it doesn't create a paid metric per
    pattern."""
    print(json.dumps({
        "_aws": {"Timestamp": int(time.time() * 1000), "CloudWatchMetrics": [{
            "Namespace": "TiniCompat", "Dimensions": [["Outcome"]],
            "Metrics": [{"Name": "Reports", "Unit": "Count"}]}]},
        "Outcome": outcome, "Reports": 1, "pattern": pattern or "none",
        "ai": ai_status or "none",
    }))


def _parse_body(event: dict) -> dict:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8", errors="replace")
    if len(body.encode()) > rules.MAX_BODY_BYTES:
        raise _TooLarge()
    try:
        return json.loads(body)
    except ValueError as e:
        raise rules.Invalid("body is not valid JSON") from e


class _TooLarge(Exception):
    pass


def _stats_update(game: str, chip_key: str, cfg_hash: str, report: dict,
                  pattern: str | None, now_iso: str) -> dict:
    counter = {"success": "successes", "crash": "crashes", "short_exit": "short_exits"}[report["outcome"]]
    names = {"#c": counter, "#cfg": "config", "#ls": "last_seen", "#chip": "chip", "#g": "game_id"}
    values = {":one": {"N": "1"}, ":now": {"S": now_iso},
              ":cfg": {"S": json.dumps(report["config"], sort_keys=True)},
              ":chip": {"S": chip_key}, ":g": {"S": game}}
    expr_add = "#c :one"
    if pattern:
        names["#p"] = f"pattern_{pattern}"
        expr_add += ", #p :one"
    return {"Update": {
        "TableName": _table(),
        "Key": {"pk": {"S": f"GAME#{game}"}, "sk": {"S": f"CHIP#{chip_key}#CFG#{cfg_hash}"}},
        "UpdateExpression": f"ADD {expr_add} SET #cfg = if_not_exists(#cfg, :cfg), "
                            "#ls = :now, #chip = :chip, #g = :g",
        "ExpressionAttributeNames": names,
        "ExpressionAttributeValues": values,
    }}


def ingest(event, context=None):
    """POST /v1/reports

    1. Validate and scrub.
    2. Classify the log (crashes and short exits only).
    3. One DynamoDB transaction: mark the report id as seen (idempotency),
       count it against the install's daily cap (abuse), and bump the
       counters for this game + chip + config and game + all chips.
    4. Store the scrubbed report in S3, keyed by report id, so a retry
       overwrites rather than duplicates.
    """
    try:
        report = rules.validate_report(_parse_body(event))
    except _TooLarge:
        return _response(413, {"error": f"body over {rules.MAX_BODY_BYTES} bytes"})
    except rules.Invalid as e:
        return _response(400, {"error": str(e)})

    report["log_tail"] = scrub(report["log_tail"])
    diagnosis = None
    if report["outcome"] != "success":
        diagnosis = classifier.classify(report["log_tail"])
    pattern = diagnosis["pattern"] if diagnosis and report["outcome"] == "crash" else None

    now = dt.datetime.now(dt.timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    epoch = int(now.timestamp())
    cfg_hash = config_hash(report["config"])
    inst = install_hash(report["install_id"])
    cap = int(os.environ.get("REPORTS_PER_INSTALL_PER_DAY", "50"))
    game = report["game_id"]

    items = [
        {"Put": {
            "TableName": _table(),
            "Item": {"pk": {"S": f"REPORT#{report['report_id']}"}, "sk": {"S": "REPORT"},
                     "expires_at": {"N": str(epoch + REPORT_TTL_S)}},
            "ConditionExpression": "attribute_not_exists(pk)",
        }},
        {"Update": {
            "TableName": _table(),
            "Key": {"pk": {"S": f"RATE#{inst}"}, "sk": {"S": f"DAY#{now.date().isoformat()}"}},
            "UpdateExpression": "ADD n :one SET expires_at = :exp",
            "ConditionExpression": "attribute_not_exists(n) OR n < :cap",
            "ExpressionAttributeValues": {":one": {"N": "1"}, ":cap": {"N": str(cap)},
                                          ":exp": {"N": str(epoch + RATE_TTL_S)}},
        }},
        _stats_update(game, report["chip"], cfg_hash, report, pattern, now_iso),
        _stats_update(game, "all", cfg_hash, report, pattern, now_iso),
    ]

    duplicate = False
    try:
        _ddb().transact_write_items(TransactItems=items)
    except ClientError as e:
        if e.response["Error"]["Code"] != "TransactionCanceledException":
            raise  # Lambda returns 500; the launcher keeps the report and retries
        reasons = [r.get("Code") for r in e.response.get("CancellationReasons", [])]
        if reasons and reasons[0] == "ConditionalCheckFailed":
            duplicate = True  # already counted; fall through and re-store the log
        elif len(reasons) > 1 and reasons[1] == "ConditionalCheckFailed":
            return _response(429, {"error": "daily report limit reached for this install"})
        else:
            # Throttling or a conflicting transaction: safe to retry later.
            return _response(503, {"error": "busy, retry later", "reasons": reasons})

    stored = {k: v for k, v in report.items() if k != "install_id"}
    stored.update({"install_hash": inst, "config_hash": cfg_hash, "received_at": now_iso,
                   "diagnosis": diagnosis})
    _s3().put_object(Bucket=os.environ["BUCKET_NAME"],
                     Key=f"reports/{report['report_id']}.json",
                     Body=json.dumps(stored).encode(), ContentType="application/json")

    # Rules didn't recognise the crash: look for a cached AI diagnosis, or
    # queue one. Never lets an AI problem fail the report, which is already
    # counted and stored by now.
    ai = None
    if diagnosis and diagnosis["pattern"] == "unknown" and ai_enabled() \
            and report["log_tail"].strip():
        try:
            ai = ai_lookup_or_enqueue(report["log_tail"], epoch)
        except Exception as e:  # noqa: BLE001 - logged, report still succeeds
            print(json.dumps({"level": "error", "msg": "ai lookup failed",
                              "error": type(e).__name__}))
            ai = None
        if ai:
            diagnosis = {**diagnosis, "ai": ai}

    if not duplicate:
        _metric(report["outcome"], pattern, ai["status"] if ai else None)
    return _response(200, {"report_id": report["report_id"], "duplicate": duplicate,
                           "config_hash": cfg_hash, "diagnosis": diagnosis})


def _diag_key(sig: str) -> dict:
    return {"pk": {"S": f"DIAG#{sig}"}, "sk": {"S": "DIAG"}}


def diag_public(item: dict) -> dict:
    """What the launcher gets to see of a cached diagnosis."""
    out = {"status": item["status"]["S"], "signature": item["pk"]["S"].split("#", 1)[1]}
    if out["status"] == "done":
        for key in ("cause", "fix", "category", "confidence", "model"):
            out[key] = item[key]["S"]
        out["try_preset"] = item.get("try_preset", {}).get("S")
        out["source"] = "ai"
    return out


def ai_lookup_or_enqueue(log_tail: str, epoch: int) -> dict:
    sig = signature.signature(log_tail)
    item = _ddb().get_item(TableName=_table(), Key=_diag_key(sig)).get("Item")
    if item and int(item.get("expires_at", {}).get("N", "0")) > epoch:
        return diag_public(item)  # cache hit (or already queued): no model call

    # Claim the signature. Only the report that wins this write queues a
    # model call; the rest see "pending".
    try:
        _ddb().put_item(
            TableName=_table(),
            Item={**_diag_key(sig), "status": {"S": "pending"},
                  "expires_at": {"N": str(epoch + DIAG_PENDING_TTL_S)}},
            ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",
            ExpressionAttributeValues={":now": {"N": str(epoch)}},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return {"status": "pending", "signature": sig}

    _sqs().send_message(
        QueueUrl=os.environ["DIAGNOSE_QUEUE_URL"],
        MessageBody=json.dumps({"signature": sig, "excerpt": signature.excerpt(log_tail)}),
    )
    return {"status": "pending", "signature": sig}


def get_diagnosis(event, context=None):
    """GET /v1/diagnoses/{signature}

    The launcher asks once after a report came back "pending".
    """
    sig = (event.get("pathParameters") or {}).get("signature", "")
    if not SIGNATURE_RE.match(sig):
        return _response(400, {"error": "bad signature"})
    item = _ddb().get_item(TableName=_table(), Key=_diag_key(sig)).get("Item")
    if not item or int(item.get("expires_at", {}).get("N", "0")) <= int(time.time()):
        return _response(404, {"error": "no diagnosis for this signature"})
    return _response(200, diag_public(item))


def _query_chip(game: str, chip_key: str) -> list[dict]:
    items, start = [], None
    while True:
        kwargs = {
            "TableName": _table(),
            "KeyConditionExpression": "pk = :pk AND begins_with(sk, :sk)",
            "ExpressionAttributeValues": {":pk": {"S": f"GAME#{game}"},
                                          ":sk": {"S": f"CHIP#{chip_key}#CFG#"}},
        }
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = _ddb().query(**kwargs)
        items.extend(page.get("Items", []))
        start = page.get("LastEvaluatedKey")
        if not start or len(items) >= 500:
            return items


def _plain(item: dict) -> dict:
    out = {"config_hash": item["sk"]["S"].rsplit("#", 1)[-1]}
    for key, val in item.items():
        if "N" in val:
            out[key] = int(val["N"])
        elif key == "config":
            out[key] = json.loads(val["S"])
    return out


def presets(event, context=None):
    """GET /v1/presets/{game}?chip=apple-m2

    Best config for this chip if one has enough reports, otherwise the best
    across all chips, otherwise nothing (the launcher keeps its bundled
    preset).
    """
    game = (event.get("pathParameters") or {}).get("game", "")
    chip = (event.get("queryStringParameters") or {}).get("chip", "other")
    if not rules.GAME_ID_RE.match(game):
        return _response(400, {"error": "bad game id"})
    if not rules.CHIP_RE.match(chip):
        return _response(400, {"error": "bad chip"})

    for chip_key in (chip, "all"):
        pick = scoring.best([_plain(i) for i in _query_chip(game, chip_key)])
        if pick:
            config = pick.pop("config")
            try:
                config = rules.validate_config(config)  # re-check on the way out
            except rules.Invalid:
                continue
            return _response(200, {
                "game_id": game, "chip": chip, "basis": chip_key, "config": config,
                "config_hash": pick["config_hash"], "score": pick["score"],
                "successes": pick.get("successes", 0), "crashes": pick.get("crashes", 0),
                "min_samples": scoring.MIN_SAMPLES,
            })
    return _response(200, {"game_id": game, "chip": chip, "basis": None, "config": None,
                           "min_samples": scoring.MIN_SAMPLES})
