# 0002: DynamoDB key design

**Status:** accepted

## Context

Two access patterns, both known in advance:

1. **Write (hot path):** "one more crash for Skyrim SE, on an M2, with
   these settings." Several times per launch-minute at scale.
2. **Read:** "the best settings for Skyrim SE on an M2," or across all
   chips if the M2 has too few reports. Once per game per install.

No ad-hoc queries, no joins, no reports across games in the request path
(analytics can read S3 instead).

## Decision

One on-demand table with string keys `pk` and `sk`:

| pk | sk | Item |
|---|---|---|
| `GAME#<game>` | `CHIP#<chip>#CFG#<hash>` | counters for one config on one chip family |
| `GAME#<game>` | `CHIP#all#CFG#<hash>` | the same counters summed over every chip |
| `REPORT#<report id>` | `REPORT` | idempotency marker, TTL 7 days |
| `RATE#<install hash>` | `DAY#<date>` | per-install daily count, TTL 2 days |

* **Write** = `UpdateItem ... ADD crashes :1` on two items (chip and all),
  inside the ingest transaction (ADR 0004). `ADD` is atomic on the server,
  so concurrent reports never lose an update and there's no
  read-modify-write.
* **Read** = `Query pk = GAME#skyrim-se AND begins_with(sk, "CHIP#apple-m2#")`.
  One request returns every config tried on that chip; the Lambda ranks
  them. If none has 5 reports, the same query with `CHIP#all#`.
* `<hash>` is the first 12 hex characters of SHA-256 over the canonical
  JSON of the settings, computed by the server. Two people with the same
  settings always land on the same item.

## Why this shape

* **The partition key is the thing you always know.** Both patterns start
  from a game, so the game is the partition key; the sort key orders
  everything inside it by chip, then config, which is what `begins_with`
  needs.
* **Pre-aggregated counters instead of raw rows.** Reading the best config
  never scans reports; it reads a handful of small items. Raw reports go
  to S3, where they're cheaper and can be queried with Athena if needed.
* **The `all` rollup is written, not computed.** The fallback is then
  one query too, at the cost of one more item in each write.
* **Ranking happens in the Lambda, not in a sort key.** The score changes
  on every report; keeping it in a key would mean deleting and re-creating
  items. A game has at most tens of configs per chip, so ranking them in
  memory is trivial.
* **Single table.** The idempotency and rate-limit items live in the same
  table so they can be in the same transaction as the counters, and TTL
  cleans them up for free.
* **On-demand capacity.** No capacity planning for unknown, bursty
  traffic. Provisioned capacity with autoscaling is cheaper once traffic
  is steady and predictable.

## Costs and limits

* **Hot partitions.** Every report for a popular game writes to the same
  partition. One partition handles 1,000 write units a second; each
  report uses 8. That's about 125 reports a second *for one game*, far
  beyond 100k users (about 1 report a second in total). If it ever
  mattered: shard the counters (`GAME#skyrim-se#3`) and sum on read.
* **Config explosion.** Free-form env values could create many configs per
  game. The allowlist (ADR 0005) limits keys and values, and `Query`
  pagination stops at 500 items.
* **Alternatives considered:** a relational database (RDS/Aurora) would
  allow ad-hoc SQL but has an hourly cost and connection management from
  Lambda (RDS Proxy); Timestream/OpenSearch fit analytics, not this
  key-value read.
