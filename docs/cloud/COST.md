# Cost estimate

Monthly cost at 10, 1,000 and 100,000 opted-in users, from
[`cost_estimate.py`](cost_estimate.py) (run it with your own numbers:
`python3 docs/cloud/cost_estimate.py --users 5000 --launches 60`).

| Service | 10 users | 1,000 users | 100,000 users |
|---|---:|---:|---:|
| API Gateway (HTTP API) | $0.00 | $0.03 | $3.30 |
| Lambda | $0.00 | $0.02 | $1.92 |
| DynamoDB | $0.01 | $0.15 | $15.17 |
| S3 | $0.00 | $0.17 | $16.58 |
| CloudWatch logs | $0.00 | $0.01 | $1.17 |
| CloudWatch metrics + alarms | $1.30 | $1.30 | $1.30 |
| **Total per month** | **$1.31** | **$1.68** | **$39.44** |
| Reports per month | 300 | 30,000 | 3,000,000 |

us-east-1 on-demand list prices, **no free tier**. Prices change: check
them in the [AWS Pricing Calculator](https://calculator.aws/) before you
quote these numbers. Nothing here is measured from real traffic; the
service hasn't had users yet.

## Assumptions

| Assumption | Value | Why |
|---|---|---|
| Launches per user per month | 30 | about one session a day, every one reported |
| Preset requests per user per month | 3 | only on a game's first launch, then cached |
| Stored report size | 8 KB | ~6 KB log tail plus fields |
| Lambda | 256 MB arm64, 120 ms ingest / 60 ms presets | small, I/O-bound handlers |
| DynamoDB writes per report | 8 WRU | 4 items in one transaction, transactions cost 2x |
| S3 retention | 3 months | 90-day lifecycle rule |
| Custom metrics | 3 | Reports by outcome. Crash patterns use Logs Insights instead |

## Reading the table

* **At 10 and 1,000 users the bill is the fixed part**: 3 custom metrics
  and 4 alarms, $1.30. The always-free tier covers 10 custom metrics, 10
  alarms and 3 dashboards, so on a new or personal account this is roughly
  **$0**. Requests are far inside the Lambda free tier (1M invocations
  and 400,000 GB-seconds a month).
* **At 100,000 users it's about $40 a month**, or $0.0004 per user.
  The two biggest lines are the same size:
  * **S3 PUTs** ($15 of $16.58): one object per report. If this
    mattered, Kinesis Data Firehose could batch reports into larger
    objects, at the cost of another service and a few minutes' delay.
    Not worth it at $15.
  * **DynamoDB writes** ($15): the transaction doubles the write cost.
    That's the price of exactly-once counting and the rate limit in one
    atomic step. Dropping the `CHIP#all` rollup item would cut it by a
    quarter, at the cost of a slower fallback query.
* **Serverless vs. a container at this scale:** the cheapest always-on
  option (a Fargate task, 0.25 vCPU / 0.5 GB, about $9/month, plus an
  Application Load Balancer at about $16/month before traffic) costs more
  at 10 users than this whole stack at 100,000, and still needs a
  database. See [ADR 0001](../adr/0001-serverless-vs-containers.md).

## AI crash diagnosis add-on (off by default)

Only with `-c aiDiagnosis=true` ([ADR 0006](../adr/0006-ai-crash-diagnosis.md)).
A "new unknown crash" is a crash the 11 rules don't recognise **and** whose
signature isn't cached yet; repeats of the same failure are answered from
DynamoDB for free. `python3 docs/cloud/cost_estimate.py --ai`:

| AI add-on | 1 new unknown crashes/day | 20 new unknown crashes/day | 100 new unknown crashes/day | 1000 new unknown crashes/day |
|---|---:|---:|---:|---:|
| Model tokens | $0.02 | $0.33 | $1.65 | $1.65 |
| Lambda (worker) | $0.00 | $0.01 | $0.04 | $0.04 |
| SQS + DynamoDB | $0.00 | $0.00 | $0.01 | $0.01 |
| CloudWatch metric + alarm | $0.40 | $0.40 | $0.40 | $0.40 |
| **Total per month** | **$0.42** | **$0.74** | **$2.10** | **$2.10** |

Per model call: $0.00055. Calls are capped at 100/day, so the model line can't pass $1.65/month.

* **Per call about $0.0006**, assuming 2,500 input and 600 output tokens
  (the excerpt is capped at 6,000 characters; `max_tokens` is 1,024).
  Real token counts are logged per call and summed on the dashboard;
  replace these assumptions with them once there is traffic.
* Token prices are Anthropic's list price for Claude Haiku 5.5. **Bedrock
  bills its own rate** (and regional endpoints are 10% more than global):
  check the Amazon Bedrock pricing page before quoting a number.
* The daily cap is the hard ceiling: at the default 100 calls/day the
  model can't cost more than about $1.65 a month, however many crashes
  arrive. Past the cap, unknown crashes get "unavailable" until the next
  day.
* Why Haiku and not a bigger model: this is classification-sized work on
  a short excerpt. A larger model is several times the price per call and
  only worth trying if Haiku's answers on real logs turn out to be poor.
* No prompt caching: the system prompt is a few hundred tokens, below the
  minimum cacheable prefix, so caching would save nothing.

## What isn't in the table

* Data transfer out: responses are a few hundred bytes. At 100k users
  it's about 1–2 GB a month, inside the 100 GB free allowance.
* CloudWatch Logs Insights queries: $0.005 per GB scanned, only when
  someone looks at the dashboard's crash-pattern widget.
* The CDK bootstrap bucket and the custom-resource Lambda that empties
  the bucket on `cdk destroy`: cents.
* Point-in-time recovery: included above at $0.20/GB, on well under a
  gigabyte.

## Cost guards in the stack

* API Gateway throttles at 50 requests/s (burst 100) for the whole API, so
  a runaway client or attack can't scale the bill without limit.
* Each install can submit at most 50 reports a day.
* With `alertEmail`, an AWS Budgets alert at 80% of $10 (actual or
  forecast).
* Log groups keep 30 days, S3 reports 90 days.
* AI diagnosis (if on): rules first, a cache per crash signature, a daily
  call cap, at most 2 concurrent workers, no retries for answers that
  can't change.
