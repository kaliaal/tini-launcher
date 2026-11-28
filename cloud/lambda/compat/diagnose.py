"""SQS worker: ask the model about one unrecognised crash signature.

    ingest ──(unknown crash, not cached)──▶ SQS ──▶ this function ──▶ Bedrock
                                                        └──▶ DynamoDB DIAG#<signature>

Failure handling (docs/adr/0006-ai-crash-diagnosis.md):

* Throttling, timeouts, 5xx: the SDK retries twice, then the message is
  reported as a batch item failure and SQS redelivers it after the
  visibility timeout. After 3 receives it goes to the dead-letter queue
  (alarmed). The "pending" marker expires, so a later crash retries.
* Refusals, bad requests, missing model access, answers that fail checks:
  cached as "unavailable" for a day. Retrying would cost money and give
  the same result.
* Daily cap reached: cached as "unavailable" (reason daily_limit) for a
  few hours, without calling the model.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import time

from botocore.exceptions import ClientError

from . import ai
from .handlers import _ddb, _diag_key, _table

DONE_TTL_S = 30 * 24 * 3600
UNAVAILABLE_TTL_S = 24 * 3600
DAILY_LIMIT_TTL_S = 6 * 3600
QUOTA_TTL_S = 2 * 24 * 3600


def _metric(outcome: str, **fields) -> None:
    """One custom metric (AiCalls, no dimensions) so the AI path adds
    about $0.30/month of CloudWatch metrics. Outcome and token counts are
    plain log fields, summed on the dashboard with Logs Insights."""
    print(json.dumps({
        "_aws": {"Timestamp": int(time.time() * 1000), "CloudWatchMetrics": [{
            "Namespace": "TiniCompat", "Dimensions": [[]],
            "Metrics": [{"Name": "AiCalls", "Unit": "Count"}]}]},
        "AiCalls": 1 if outcome in ("done", "rejected", "unavailable") else 0,
        "ai_outcome": outcome, **fields,
    }))


def _take_quota(now: dt.datetime) -> bool:
    """Count this call against the daily cap for the whole service. One
    conditional update, so concurrent workers can't overshoot."""
    cap = int(os.environ.get("AI_DAILY_CAP", "100"))
    try:
        _ddb().update_item(
            TableName=_table(),
            Key={"pk": {"S": "AIQUOTA#all"}, "sk": {"S": f"DAY#{now.date().isoformat()}"}},
            UpdateExpression="ADD n :one SET expires_at = :exp",
            ConditionExpression="attribute_not_exists(n) OR n < :cap",
            ExpressionAttributeValues={":one": {"N": "1"}, ":cap": {"N": str(cap)},
                                       ":exp": {"N": str(int(now.timestamp()) + QUOTA_TTL_S)}},
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def _store(sig: str, status: str, ttl_s: int, now: dt.datetime, **fields) -> None:
    item = {**_diag_key(sig), "status": {"S": status},
            "created_at": {"S": now.isoformat(timespec="seconds")},
            "expires_at": {"N": str(int(now.timestamp()) + ttl_s)}}
    for key, val in fields.items():
        if val is None:
            continue
        item[key] = {"N": str(val)} if isinstance(val, int) else {"S": str(val)}
    _ddb().put_item(TableName=_table(), Item=item)


def process(message: dict) -> str:
    sig, excerpt = message["signature"], message["excerpt"]
    now = dt.datetime.now(dt.timezone.utc)
    if not _take_quota(now):
        _store(sig, "unavailable", DAILY_LIMIT_TTL_S, now, reason="daily_limit")
        _metric("daily_limit", signature=sig)
        return "daily_limit"
    try:
        answer = ai.diagnose(excerpt)
    except ai.Rejected as e:
        _store(sig, "unavailable", UNAVAILABLE_TTL_S, now, reason=f"rejected: {e}")
        _metric("rejected", signature=sig, reason=str(e))
        return "rejected"
    except ai.Unavailable as e:
        _store(sig, "unavailable", UNAVAILABLE_TTL_S, now, reason=str(e)[:200])
        _metric("unavailable", signature=sig, reason=str(e)[:200])
        return "unavailable"
    usage = answer.pop("usage")
    _store(sig, "done", DONE_TTL_S, now, model=ai.model_id(), **answer, **usage)
    _metric("done", signature=sig, category=answer["category"],
            confidence=answer["confidence"], **usage)
    return "done"


def handler(event, context=None):
    """SQS batch with ReportBatchItemFailures: only the messages that hit
    a transient error come back; the rest are deleted."""
    failures = []
    for record in event.get("Records", []):
        try:
            process(json.loads(record["body"]))
        except (KeyError, ValueError):
            # Malformed message: retrying can't fix it.
            print(json.dumps({"level": "error", "msg": "bad message",
                              "id": record.get("messageId")}))
        except Exception as e:  # noqa: BLE001 - transient: let SQS redeliver
            print(json.dumps({"level": "warn", "msg": "will retry",
                              "error": type(e).__name__, "id": record.get("messageId")}))
            _metric("error", error=type(e).__name__)
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
