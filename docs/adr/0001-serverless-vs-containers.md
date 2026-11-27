# 0001: API Gateway + Lambda instead of containers

**Status:** accepted

## Context

The service has two endpoints doing small amounts of work: validate a
JSON body, run some regular expressions, write to a database, read from a
database. Traffic is unknown (zero today) and bursty: launches cluster in
evenings and weekends. One person runs it, part-time, on a personal budget.

## Decision

HTTP API (API Gateway v2) in front of two Lambda functions (Python 3.13,
arm64, 256 MB), one per route.

## Options considered

| | Lambda + HTTP API | ECS Fargate + ALB | EC2 / Lightsail |
|---|---|---|---|
| Cost at zero traffic | $0 | ~$25/month (task + load balancer) | ~$5–10/month |
| Cost at 100k users | ~$5 for compute + API (see COST.md) | ~$25–40, flat | flat, but one box |
| Scaling | automatic, per request | autoscaling rules to write and tune | manual |
| Patching the OS / runtime | AWS | AWS for the host, me for the image | me |
| Cold starts | yes, ~200–400 ms for a small Python function | no | no |
| Long-running work | 15 min max | unlimited | unlimited |

## Why

* **Scale to zero.** A side project with no users should cost nothing.
  Lambda and HTTP API bill per request; a container bills per hour.
* **Nothing to operate.** No images to patch, no autoscaling policy, no
  health checks to tune.
* **The workload fits.** Each request is a few milliseconds of CPU and
  one or two network calls; nothing needs a warm in-memory cache or a
  long-lived connection.
* **HTTP API, not REST API:** about 70% cheaper per request ($1.00 vs
  $3.50 per million) and lower latency. REST API features it lacks (usage
  plans with API keys, request validation, caching) don't help here:
  API keys can't be kept secret in a desktop app (ADR 0005), and the
  Lambda validates more strictly than a JSON schema would.
* **arm64 (Graviton):** about 20% cheaper per GB-second than x86, and the
  code is pure Python, so nothing to recompile.
* **One function per route:** each gets its own IAM role (ingest can
  write, presets can only query), its own alarms and its own metrics.

## Costs and when to revisit

* **Cold starts.** The first request after idle takes a few hundred
  milliseconds more. Uploads happen in the background after a game
  exits, and the preset request has a 3 s timeout with a fallback, so
  users never wait on it. If it mattered: provisioned concurrency for the
  presets function.
* **Per-request pricing crosses over** with containers at sustained high
  throughput, very roughly tens of requests per second around the clock.
  100k users averages about 1.3 requests per second.
* **Switch to containers if** requests start doing heavy work (e.g. ML
  classification of logs with a large model loaded in memory), need more
  than 15 minutes, or traffic becomes steady enough that a flat price wins.
