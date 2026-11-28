# 0006: AI diagnosis for crashes the rules don't recognise

Status: accepted, off by default (`-c aiDiagnosis=true` to deploy it).
Nothing about its accuracy or cost has been measured yet: the service has
no real crash logs.

## Context

`classifier.py` sorts a crash log into one of 11 known failure patterns
with regular expressions. That is free, instant, deterministic and
testable, and it covers the common failures. Everything else lands in
"unknown", and the person gets "No known failure pattern matched", which
helps nobody. Writing a new pattern needs someone to read the unknown logs
in S3 first.

A language model can read an unfamiliar Wine/DXVK log and make a
reasonable guess. It also costs money per call, takes seconds, can be
wrong, and reads text that anyone can make a game print, so the log is
untrusted input.

## Decision

**Rules first, model as the fallback.** Only a crash or short exit whose
log the rules classify as "unknown" goes to the model. Known patterns never
do. The rules answer stays in the response; the AI answer is added next to
it, labelled as AI.

**Asynchronous, through a queue.** The ingest Lambda never calls the model.
It puts a message on SQS and answers "pending"; a separate worker calls
Amazon Bedrock and caches the result; the launcher asks
`GET /v1/diagnoses/{signature}` later (at most once a minute, only while
the game's detail page is open). Ingest stays fast (its p95 alarm is 3 s)
and a Bedrock outage can't fail a launch report.

```
ingest ──(unknown, not cached)──▶ SQS ──▶ diagnose worker ──▶ Bedrock (Claude Haiku 5.5)
          │                        └─▶ DLQ after 3 tries (alarm)   └──▶ DynamoDB DIAG#<sig>
          └─(cached)── answer straight from DynamoDB, no model call
```

**Cache by crash signature.** `signature.py` keeps only the error lines of
a log, replaces what varies between runs (thread ids, addresses, numbers,
times) and hashes the result. The same failure on two Macs gets the same
16-character signature, so the model is asked once per distinct failure,
not once per crash. The first report claims the signature with a
conditional write (a "pending" marker, 6-hour TTL); the rest see "pending"
and queue nothing. Answers are cached 30 days, failures 1 day.

**Small model, small input, small output.** Claude Haiku 5.5 on Bedrock
(`anthropic.claude-haiku-5-5`, changeable with `-c aiModelId=`), effort
`low`, `max_tokens` 1024. The model gets an excerpt: the error lines plus
the last 15 lines, at most 6,000 characters, not the 32,000-character
tail.

**Guardrails, in layers**, because a crash log is attacker-controlled
text:

| Risk | Control |
|---|---|
| Personal data reaches the model | The log is scrubbed on the Mac, at ingest, and again when the excerpt is built; long opaque tokens (keys, session ids) are redacted; the message carries no install id, game id, config or report id |
| Prompt injection from the log ("ignore previous instructions...") | Log inside `<crash_log>` tags, any tag in the log removed, system prompt says the content is data; no tools; structured output (JSON schema with enums), so the model can't change the shape of its answer |
| A manipulated answer harms the player | Server-side checks after the schema: length limits, no links, no `curl`/`wget`/`sudo`/`rm -rf`/pipe-to-shell/`DYLD_`/`WINEDLLPATH`, preset only from the six generic presets we ship. Failing answers are dropped, not shown. The launcher shows the answer as "AI, unverified" and **never applies it**; community presets stay rules-and-votes only |
| Runaway cost | Off by default; daily cap for the whole service (`AI_DAILY_CAP`, default 100 calls, one conditional DynamoDB update so concurrent workers can't overshoot); SQS `MaximumConcurrency` 2; cache; the existing per-install report cap and API throttle; the budget alert |
| Retrying things that won't change | Refusals, 4xx (bad model id, model access not enabled, IAM), cut-off or rejected answers are cached as "unavailable" for a day and not retried |
| Bedrock slow, throttled or down | Each attempt is capped at 15 s (3 s to connect) and the SDK retries once, so a call ends in about 35 s at worst, inside the 60 s Lambda timeout; the worker also won't start a call it can't finish. Then the message goes back to SQS (partial batch failure). On the 3rd receive the signature is cached as "unavailable" with the reason. Every call logs start, end, duration, request id and token counts |

**Anthropic SDK through Claude in Amazon Bedrock.** The worker uses the
Anthropic Python SDK's `AnthropicBedrockMantle` client, which calls the
Messages API on the `bedrock-mantle` endpoint, signed with the Lambda
role's credentials (SigV4, no API key anywhere). The SDK ships in a Lambda
layer built by `cloud/scripts/build_ai_layer.sh` for Linux arm64; only the
worker has it.

**IAM.** The worker may call `bedrock-mantle:CreateInference`, write
`DIAG#`/`AIQUOTA#` items, and consume its queue. Nothing else: no S3, no
reads of reports. The resource is `*` narrowed to the deployment region
with `aws:RequestedRegion`, because AWS doesn't document a model-level
ARN format for the bedrock-mantle endpoint yet; the model id is fixed in
the function's environment. Scoping it to the model ARN is a follow-up
once that format is documented.

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Call the model inside ingest | Adds seconds to every unknown crash, couples report success to Bedrock availability, and can't be rate-limited without failing reports |
| Model for every crash | Pays for answers the rules already give for free and better; makes results non-deterministic for known failures |
| Bigger model (Sonnet, Opus) | Several times the price per call for a classification-sized task. Worth trying only if the small model's answers turn out to be poor on real logs |
| Bedrock Guardrails (managed content filters) | Adds a per-call cost and mostly targets harmful content; the main risks here (links, commands, invalid presets) are domain-specific and cheaper to check in code. Worth adding if the service ever lets the model see free text from users |
| Cache by game + signature | Fewer cache hits; most Wine failures don't depend on the game |
| Auto-apply the model's suggestion | One injected log could change settings on many Macs. Applied settings stay limited to the allowlisted, vote-ranked presets (ADR 0005) |

## Consequences

* A second kind of answer the person has to judge. The UI labels it.
* A new paid dependency and a new data flow: the scrubbed excerpt goes to
  Bedrock, inside the same AWS account (PRIVACY.md). Claude in Amazon
  Bedrock runs on AWS-managed infrastructure without Anthropic operator
  access; read AWS's "Data protection in Amazon Bedrock" page before
  turning it on in production.
* New items in the table (`DIAG#`, `AIQUOTA#`), two queues, two functions,
  one layer, one alarm, one custom metric.
* The model's `category` guess for unknown crashes is logged. When many
  unknown logs get the same category, that's the signal to write a new
  regex pattern and stop paying for those calls.

## Lesson from the first deploy (2026-11-28)

The first version gave each attempt a 20 s timeout with 2 SDK retries
(up to 60 s) inside a 30 s Lambda, and logged nothing before the call.
Every run was killed by the Lambda timeout with no application log line,
and diagnoses stayed "pending" forever. The fix is the row above: the
client's worst case must be shorter than the function's timeout, the
handler must check the time it has left, and the call must log before
and after. `cloud/scripts/check_bedrock.py` runs the same call from a
laptop to separate "Bedrock or model access" problems from "Lambda"
problems.

## How to know if it works (once there is data)

None of these are measured yet. With real traffic, look at the dashboard's
"AI diagnosis outcomes and tokens" and "AI cache use" widgets for: cache
hit rate (cached `done` vs. new `pending`), cost per call (tokens x price),
how often answers are rejected, and, by reading a sample of answers next
to their logs, whether they are right.
