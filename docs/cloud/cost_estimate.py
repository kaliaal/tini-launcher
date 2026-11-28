#!/usr/bin/env python3
"""Monthly cost estimate for the compatibility service.

    python3 docs/cloud/cost_estimate.py            # prints the table in COST.md
    python3 docs/cloud/cost_estimate.py --users 5000 --launches 60
    python3 docs/cloud/cost_estimate.py --ai       # AI crash diagnosis add-on

Prices are us-east-1 on-demand list prices with no free tier. Check them
in the AWS Pricing Calculator before quoting; they change. Every
assumption is a named constant below so it can be argued with.
"""

from __future__ import annotations

import argparse

# ---- Prices (USD, us-east-1) ----------------------------------------------
HTTP_API_PER_M = 1.00             # HTTP API, per million requests (first 300M)
LAMBDA_REQ_PER_M = 0.20           # per million invocations
LAMBDA_GB_S_ARM = 0.0000133334    # per GB-second, arm64
DDB_WRU_PER_M = 0.625             # on-demand, per million write request units
DDB_RRU_PER_M = 0.125             # on-demand, per million read request units
DDB_GB_MONTH = 0.25
DDB_PITR_GB_MONTH = 0.20
S3_PUT_PER_K = 0.005              # PUT requests, per thousand
S3_GB_MONTH = 0.023
CW_LOGS_INGEST_GB = 0.50
CW_LOGS_STORE_GB = 0.03
CW_CUSTOM_METRIC = 0.30           # per metric per month
CW_ALARM = 0.10                   # per standard alarm per month
CW_DASHBOARD = 3.00               # per dashboard per month (first 3 are free)

# ---- Assumptions ----------------------------------------------------------
LAUNCHES_PER_USER = 30            # one game session a day, all opted in
PRESET_GETS_PER_USER = 3          # first launch of ~3 new games a month
REPORT_KB = 8                     # stored JSON: ~6 KB log tail + fields
INGEST_MS, PRESETS_MS = 120, 60   # Lambda billed duration
LAMBDA_GB = 0.25                  # 256 MB
WRU_PER_REPORT = 8                # 4 items in one transaction, x2 for transactions
RRU_PER_GET = 1                   # up to 2 small eventually consistent queries
LOG_KB_PER_INVOCATION = 0.7       # START/END/REPORT lines + one EMF line
S3_RETENTION_MONTHS = 3           # 90-day lifecycle rule
CUSTOM_METRICS = 3                # Reports x {success, crash, short_exit}
ALARMS = 4


def estimate(users: int, launches: int = LAUNCHES_PER_USER) -> dict[str, float]:
    reports = users * launches
    gets = users * PRESET_GETS_PER_USER
    requests = reports + gets
    gb_s = (reports * INGEST_MS + gets * PRESETS_MS) / 1000 * LAMBDA_GB
    s3_gb_stored = reports * REPORT_KB * S3_RETENTION_MONTHS / 1024 / 1024
    ddb_gb = max(0.01, reports * 0.0001 / 1024)  # counters + 7-day id markers, tiny
    log_gb = requests * LOG_KB_PER_INVOCATION / 1024 / 1024
    return {
        "API Gateway (HTTP API)": requests / 1e6 * HTTP_API_PER_M,
        "Lambda": requests / 1e6 * LAMBDA_REQ_PER_M + gb_s * LAMBDA_GB_S_ARM,
        "DynamoDB": (reports * WRU_PER_REPORT / 1e6 * DDB_WRU_PER_M
                     + gets * RRU_PER_GET / 1e6 * DDB_RRU_PER_M
                     + ddb_gb * (DDB_GB_MONTH + DDB_PITR_GB_MONTH)),
        "S3": reports / 1000 * S3_PUT_PER_K + s3_gb_stored * S3_GB_MONTH,
        "CloudWatch logs": log_gb * CW_LOGS_INGEST_GB + log_gb * CW_LOGS_STORE_GB,
        "CloudWatch metrics + alarms": CUSTOM_METRICS * CW_CUSTOM_METRIC + ALARMS * CW_ALARM,
    }


# ---- AI crash diagnosis (only with -c aiDiagnosis=true) -------------------
# Claude Haiku 5.5. These are Anthropic's list prices (prompts <= 100K
# tokens). Amazon Bedrock bills it at its own rate, and regional endpoints
# cost 10% more than global ones: look up the Bedrock price before quoting.
AI_INPUT_PER_M = 0.10
AI_OUTPUT_PER_M = 0.50
AI_INPUT_TOKENS = 2_500           # system prompt + schema + excerpt (max 6,000 chars)
AI_OUTPUT_TOKENS = 600            # JSON answer plus low-effort thinking
AI_WORKER_MS = 4_000              # waiting on the model
AI_DAILY_CAP = 100                # AI_DAILY_CAP in the stack
AI_EXTRA_METRICS, AI_EXTRA_ALARMS = 1, 1


def ai_per_call() -> float:
    return (AI_INPUT_TOKENS * AI_INPUT_PER_M + AI_OUTPUT_TOKENS * AI_OUTPUT_PER_M) / 1e6


def ai_estimate(calls_per_day: float) -> dict[str, float]:
    calls = min(calls_per_day, AI_DAILY_CAP) * 30
    return {
        "Model tokens": calls * ai_per_call(),
        "Lambda (worker)": calls / 1e6 * LAMBDA_REQ_PER_M
                           + calls * AI_WORKER_MS / 1000 * LAMBDA_GB * LAMBDA_GB_S_ARM,
        "SQS + DynamoDB": calls * 3 / 1e6 * 0.40 + calls * 2 / 1e6 * DDB_WRU_PER_M,
        "CloudWatch metric + alarm": AI_EXTRA_METRICS * CW_CUSTOM_METRIC + AI_EXTRA_ALARMS * CW_ALARM,
    }


def ai_table(rates: list[float]) -> str:
    rows = {r: ai_estimate(r) for r in rates}
    head = "| AI add-on | " + " | ".join(f"{r:g} new unknown crashes/day" for r in rates) + " |"
    lines = [head, "|---|" + "---:|" * len(rates)]
    for s in next(iter(rows.values())):
        lines.append(f"| {s} | " + " | ".join(f"${rows[r][s]:,.2f}" for r in rates) + " |")
    lines.append("| **Total per month** | " + " | ".join(
        f"**${sum(rows[r].values()):,.2f}**" for r in rates) + " |")
    lines.append(f"\nPer model call: ${ai_per_call():.5f}. "
                 f"Calls are capped at {AI_DAILY_CAP}/day, so the model line can't pass "
                 f"${AI_DAILY_CAP * 30 * ai_per_call():.2f}/month.")
    return "\n".join(lines)


def table(user_counts: list[int], launches: int) -> str:
    rows = {n: estimate(n, launches) for n in user_counts}
    services = list(next(iter(rows.values())))
    head = "| Service | " + " | ".join(f"{n:,} users" for n in user_counts) + " |"
    sep = "|---|" + "---:|" * len(user_counts)
    lines = [head, sep]
    for s in services:
        lines.append(f"| {s} | " + " | ".join(f"${rows[n][s]:,.2f}" for n in user_counts) + " |")
    lines.append("| **Total per month** | " + " | ".join(
        f"**${sum(rows[n].values()):,.2f}**" for n in user_counts) + " |")
    lines.append("| Reports per month | " + " | ".join(
        f"{n * launches:,}" for n in user_counts) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, nargs="*", default=[10, 1_000, 100_000])
    ap.add_argument("--launches", type=int, default=LAUNCHES_PER_USER)
    ap.add_argument("--ai", action="store_true", help="print the AI diagnosis add-on table")
    args = ap.parse_args()
    if args.ai:
        print(ai_table([1, 20, 100, 1000]))
    else:
        print(table(args.users, args.launches))
