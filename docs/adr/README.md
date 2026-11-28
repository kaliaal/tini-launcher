# Design decision records

Short records of the choices behind the compatibility service: the
context, what was decided, what else was considered, and what it costs.

| # | Decision |
|---|---|
| [0001](0001-serverless-vs-containers.md) | API Gateway + Lambda, not containers |
| [0002](0002-dynamodb-key-design.md) | One DynamoDB table keyed by game, then chip + config |
| [0003](0003-privacy-and-anonymization.md) | Opt-in, coarse hardware class, scrub twice, expire logs |
| [0004](0004-failure-handling-and-retries.md) | Client outbox + idempotent, transactional ingest |
| [0005](0005-security-and-least-privilege.md) | No client secrets, allowlists both ways, per-function IAM |
| [0006](0006-ai-crash-diagnosis.md) | Rules first, then Claude Haiku on Bedrock for unknown crashes, async and cached by signature (off by default) |
