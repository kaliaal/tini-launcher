# Compatibility service: architecture

"ProtonDB, but automated, for Apple Silicon." Every opted-in launch reports
whether it worked. The service turns those reports into a score per game,
per chip family, per set of settings, and hands the best one to the next
person who launches that game.

## The problem it solves

Getting a Windows game running under Wine on a Mac means guessing: which
Windows version to report, DXVK or not, which DLL overrides. The answers
that exist are scattered and typed in by hand:

| Existing source | What it does | Gap |
|---|---|---|
| ProtonDB | Crowdsourced "does it run" reports | Linux / Steam Deck, typed by hand, free text |
| WineHQ AppDB, CodeWeavers DB | Per-app compatibility ratings | Manual, often outdated |
| Lutris | Community install scripts | No feedback from real launches |
| Steam Deck Verified | Valve tests games itself | One device only |

What's missing is the automatic, Mac-specific part: real launch results
feeding a score per chip family, crash logs that get a diagnosis, and the
best settings applied without anyone typing anything.

## Diagram

```mermaid
flowchart LR
  subgraph Mac["User's Mac (opt-in)"]
    L[tini launcher<br/>Electron + Python]
    W[watcher process<br/>waits for game exit]
    O[(outbox<br/>on disk)]
    L -- launch --> W
    W -- report --> O
  end

  subgraph AWS["AWS (one CDK stack)"]
    G[API Gateway<br/>HTTP API<br/>throttled 50 rps]
    I[Lambda ingest<br/>validate, scrub,<br/>classify]
    P[Lambda presets<br/>rank by Wilson score]
    D[(DynamoDB<br/>counters per game,<br/>chip, config)]
    S[(S3<br/>scrubbed reports<br/>90-day expiry)]
    C[CloudWatch<br/>dashboard, alarms]
    N[SNS email]
  end

  O -- "POST /v1/reports<br/>(retry with backoff)" --> G
  L -- "GET /v1/presets/{game}?chip=<br/>(first launch only)" --> G
  G --> I
  G --> P
  I -- "1 transaction" --> D
  I -- PutObject --> S
  P -- Query --> D
  I -. logs + EMF metrics .-> C
  P -. logs .-> C
  C -- alarm --> N
```

Plain-text version:

```
 Mac                                        AWS
 ───                                        ───
 launcher ─▶ watcher ─▶ outbox ──POST /v1/reports──▶ API GW ─▶ λ ingest ─┬─▶ DynamoDB (counters)
    │         (waits      (disk,                     (HTTP API,          └─▶ S3 (scrubbed log)
    │          for exit)   retries)                   throttled)
    └───────────────────GET /v1/presets/{game}──────▶ API GW ─▶ λ presets ──▶ DynamoDB (query)
                                                     CloudWatch: logs, EMF metrics, dashboard, 4 alarms ─▶ SNS
```

With AI diagnosis on (`-c aiDiagnosis=true`, off by default), unknown
crashes take one more path:

```
 λ ingest ─(unknown crash, signature not cached)─▶ SQS ─▶ λ diagnose ─▶ Amazon Bedrock (Claude Haiku 5.5)
    │                                               └─▶ DLQ (alarm)  └──▶ DynamoDB DIAG#<signature>
    └─(signature cached)─▶ answer from DynamoDB, no model call
 launcher ──GET /v1/diagnoses/{signature}──▶ API GW ─▶ λ diagnosis-read ──▶ DynamoDB (GetItem)
```

## A report's journey

1. **Launch.** With "Send anonymous launch results" on, `launcher.launch()`
   starts a detached `python3 -m tini watch` process instead of starting the
   game directly. The GUI returns immediately, as before.
2. **Exit.** The watcher waits for the game, then decides the outcome:
   non-zero exit is `crash`, clean exit after 60 s or more is `success`,
   clean exit in under 60 s is `short_exit` (often a launcher handing off to
   the real game, so it counts for neither side).
3. **Outbox.** The report (game, settings, chip family, macOS major, Wine
   major.minor, outcome, scrubbed log tail) is written atomically to
   `$TINI_HOME/telemetry/outbox/<report_id>.json`.
4. **Upload.** `telemetry.flush()` POSTs each due report. 200 deletes it,
   400/413 drops it (resending won't help), 429/5xx/offline keeps it with
   exponential backoff and jitter. Gives up after 10 attempts or 14 days.
5. **Ingest Lambda.** Validates every field against an allowlist, scrubs the
   log again, classifies it into one of 11 failure patterns, then runs one
   DynamoDB transaction (see below) and writes the report to S3 under its
   report id. Returns the diagnosis, which the GUI shows as "Likely cause"
   and "Try".
5b. **AI fallback (only if deployed with it).** If the rules said
   `unknown`, ingest computes a crash signature (error lines with
   addresses, thread ids and numbers normalised, hashed). A cached answer
   comes back in the same response; otherwise the first report with that
   signature claims it and queues one message, and the response says
   `"ai": {"status": "pending"}`. The worker checks the daily cap, sends a
   scrubbed excerpt to Claude Haiku 5.5 on Bedrock with a JSON schema,
   checks the answer, and caches it. The GUI fetches it later and shows it
   as "AI, unverified". See [ADR 0006](../adr/0006-ai-crash-diagnosis.md).
6. **Next user.** On a game's first launch with "Use community presets" on,
   the launcher calls `GET /v1/presets/{game}?chip=apple-m2`. The presets
   Lambda returns the best config for that chip with at least 5 reports,
   else the best across all chips, else nothing. The launcher checks it
   against the same allowlist, applies it on top of the bundled preset
   (never over the user's own overrides), and caches it.

## API

| Route | Body / params | Responses |
|---|---|---|
| `POST /v1/reports` | report JSON, at most 64 KB | 200 `{report_id, duplicate, config_hash, diagnosis}`, 400 invalid, 413 too large, 429 daily cap, 503 retry |
| `GET /v1/presets/{game}` | `?chip=apple-m1..m9 \| intel-x86 \| other` | 200 `{basis, config, score, successes, crashes}` or `config: null` |
| `GET /v1/diagnoses/{signature}` (AI on only) | 16 hex characters | 200 `{status: pending \| done \| unavailable, cause, fix, try_preset, confidence}`, 404 unknown or expired |

There is no login. A desktop app can't keep a secret, so an API key baked
into it would be public within a day. Abuse is handled with throttling,
a per-install daily cap and scoring that needs volume (see
[ADR 0005](../adr/0005-security-and-least-privilege.md)).

## Data model

One DynamoDB table, `pk` + `sk` strings, on-demand. Details and the
reasoning are in [ADR 0002](../adr/0002-dynamodb-key-design.md).

| pk | sk | Holds |
|---|---|---|
| `GAME#skyrim-se` | `CHIP#apple-m2#CFG#3fa1c9e0b2d4` | `successes`, `crashes`, `short_exits`, `pattern_<name>` counters, `config` |
| `GAME#skyrim-se` | `CHIP#all#CFG#3fa1c9e0b2d4` | same counters across all chips (fallback) |
| `REPORT#<uuid>` | `REPORT` | marks a report as counted; TTL 7 days |
| `RATE#<install hash>` | `DAY#2026-11-27` | reports from one install today; TTL 2 days |
| `DIAG#<signature>` | `DIAG` | AI diagnosis cache: pending (6 h), done (30 days), unavailable (1 day) |
| `AIQUOTA#all` | `DAY#2026-11-27` | model calls today, against `AI_DAILY_CAP`; TTL 2 days |

The ingest transaction:

```
TransactWriteItems
  Put    REPORT#<id>                  if attribute_not_exists(pk)   -> duplicate? return 200, don't count
  Update RATE#<install>/DAY#<today>   ADD n 1 if n < 50              -> over the cap? return 429
  Update GAME#<g>/CHIP#<chip>#CFG#<h> ADD crashes 1, pattern_x 1
  Update GAME#<g>/CHIP#all#CFG#<h>    ADD crashes 1, pattern_x 1
```

All four succeed or none do, so a retry can never double-count and a
rate-limited report never touches the scores.

## Crash patterns

`cloud/lambda/compat/classifier.py`, first match wins, most specific first:

`anti_cheat`, `bad_exe_format`, `rosetta_missing`, `vulkan_missing`,
`dxvk_device`, `d3d_feature_level`, `dotnet_missing`, `missing_dll`,
`fd_limit`, `out_of_memory`, `page_fault`, else `unknown`.

These are regular expressions over error lines Wine, DXVK and MoltenVK
print. They are a starting set written from those message formats; the
test samples are hand-written, not captured from real crashes. The
dashboard's "Top crash patterns" widget shows how many land in `unknown`,
and the raw scrubbed logs are in S3 for writing new patterns.

## Monitoring

* **Dashboard** `tini-compat-<stage>`: reports by outcome, top crash
  patterns (Logs Insights over the ingest logs, so no paid metric per
  pattern), API requests/4xx/5xx and p95 latency, Lambda errors and p95
  duration, DynamoDB consumed capacity.
* **Alarms** to an SNS topic (e-mail if you pass `alertEmail`): ingest
  errors, presets errors, API 5xx, ingest p95 over 3 s for 15 minutes.
* **AI diagnosis** (if on): model calls per hour, DLQ depth, outcomes and
  summed tokens per outcome, and cache use for unknown crashes; one more
  alarm when the DLQ isn't empty.
* **Budget**: with `alertEmail`, an AWS Budgets alert at 80% of
  `monthlyBudgetUsd` (default $10), actual or forecast.

## Where the code is

| Path | What |
|---|---|
| `cloud/lambda/compat/` | handlers, validation rules, scrubbing, classifier, scoring; `signature.py`, `ai.py`, `diagnose.py` for AI diagnosis |
| `cloud/scripts/build_ai_layer.sh` | builds the Anthropic SDK Lambda layer (AI diagnosis only) |
| `cloud/infra/` | CDK app (Python) |
| `cloud/local_server.py` | the real handlers on localhost, moto for DynamoDB and S3 |
| `cloud/tests/` | unit tests, moto handler tests, CDK assertions, end-to-end loop |
| `backend/tini/telemetry.py` | outbox, scrubbing, retries, chip family |
| `backend/tini/watch.py` | detached process that waits for the game and queues the report |
| `backend/tini/community.py` | fetch, validate, cache and apply community presets |
