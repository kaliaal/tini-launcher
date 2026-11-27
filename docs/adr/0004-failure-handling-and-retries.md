# 0004: Failure handling and retries

**Status:** accepted

## Context

Things will fail: the Mac is offline, Lambda is throttled, DynamoDB
rejects a transaction, a request times out after the server already
processed it. Two rules: never lose a report the user agreed to send, and
never count one twice (that would skew the scores).

## Decision

**On the Mac: an outbox.**

* The watcher writes each report to `outbox/<report_id>.json` (write to a
  temp file, then rename, so a crash mid-write never leaves half a file),
  then tries to upload.
* Upload results:

  | Response | Action |
  |---|---|
  | 200 | delete; store the diagnosis for the GUI |
  | 400, 413 | delete: the server will never accept it, retrying is pointless (a poison message) |
  | 429, 5xx, timeout, offline | keep; next attempt after a random delay up to 1, 2, 4 ... minutes, max 6 hours |
  | 10 attempts or 14 days old | delete |

* Random ("full jitter") backoff stops many Macs that came back online at
  the same moment from retrying in lockstep.
* Every watcher run also retries older reports, so the outbox drains the
  next time any game is played.

**On the server: idempotent, all-or-nothing writes.**

* Each report carries a random `report_id`. The ingest transaction starts
  with `Put REPORT#<id> if attribute_not_exists`. A retry of a report that
  was already counted fails only that condition; the Lambda answers 200
  `duplicate: true` and doesn't count it again.
* The counters, the rate limit and the idempotency marker are in **one
  `TransactWriteItems`**, so there's no state where the report is marked
  as seen but not counted, or counted but not marked.
* S3 is written after the transaction, under a key that is the report id.
  On a retry (including a duplicate) the object is simply written again,
  so a failed S3 write heals itself on the next retry.
* Status codes tell the client what to do: 400/413 mean "don't retry",
  429/503/500 mean "retry later".

**For the presets read: fail open.** A 3-second timeout; on any error the
launcher uses its bundled preset and says nothing. The feature is an
improvement, never a dependency.

## Why not a queue (SQS) between API Gateway and Lambda?

API Gateway can write straight to SQS and a Lambda can drain it. That
absorbs bursts and gives a dead-letter queue. It was left out because:

* the launcher already is the durable queue (the outbox), with retries;
* the client wants the diagnosis in the response, which an async queue
  can't return;
* at 100k users the load averages about 1 request a second.

Add it if ingest grows heavier (e.g. a slow ML classifier), if
throttling alarms start firing, or if diagnoses move to a later
"check back" call.

## Known gaps

* A report counted (transaction done) whose S3 write then failed, and
  which is never retried, is counted without its log. Rare, and only
  affects pattern research, not scores.
* A game force-quit by the user exits non-zero and is reported as a crash.
  The Wilson ranking (needs several reports) dampens one-off noise.
