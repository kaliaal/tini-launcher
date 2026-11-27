# 0005: Security and least privilege

**Status:** accepted

## Context

The service accepts anonymous writes from the internet, and what it
returns is applied automatically to other people's Wine environment. That
second part is the real risk: a poisoned preset that sets
`DYLD_INSERT_LIBRARIES` or `WINEDLLPATH` would load an attacker's code on
every Mac that pulled it.

## Decision

**No secrets in the client.** There's no API key or login. A desktop app
ships to users, so any key in it is public. Pretending otherwise adds
complexity and no security. Abuse is limited by:

* API Gateway stage throttling: 50 requests/s, burst 100, for the API;
* a per-install cap of 50 reports a day, enforced in the same DynamoDB
  transaction as the counters;
* a 64 KB body limit and a strict schema (unknown fields rejected);
* ranking that needs at least 5 reports and rewards volume (Wilson score).

**Allowlist what a preset may contain, on both sides.**

* Settings: Windows version, arch, DXVK on/off, DLL overrides (lowercase
  names, modes `n`, `b`, `n,b`, `b,n` or empty).
* Environment variables: only `DXVK_*`, `MVK_CONFIG_*`, `WINEESYNC`,
  `WINEMSYNC`; never anything ending in `_PATH` or `_FILE`; values limited
  to 64 safe characters. No `args`, no prefix choice.
* The server rejects a report that breaks this, and re-validates a preset
  before returning it. The launcher checks again before applying it, and
  then runs the normal preset validation (which already refuses
  `PROCESSOR_*` overrides). The architecture is never taken from the
  community: it comes from the `.exe`.
* The user's own `games.json` always wins over a community preset.

**Least-privilege IAM, written by hand.**

| Role | Allowed | On |
|---|---|---|
| ingest function | `dynamodb:PutItem`, `dynamodb:UpdateItem` | the table only |
| ingest function | `s3:PutObject` | `reports/*` in the bucket only |
| presets function | `dynamodb:Query` | the table only |

CDK's `table.grantWriteData()` would have been one line, but it also
grants `DeleteItem` and `BatchWriteItem`, which the code never uses. The
CDK tests (`cloud/tests/test_stack.py`) fail if a wildcard action or
resource appears, or if either function gets another permission.
Both roles also get AWS's basic execution policy so they can write logs.

**Data at rest and in transit.**

* S3: all public access blocked, ACLs disabled (bucket owner enforced),
  S3-managed encryption, a bucket policy that denies non-HTTPS requests.
* DynamoDB: encrypted at rest by default; point-in-time recovery on.
* The launcher accepts only `https://` API URLs (plus `http://127.0.0.1`
  for the local test server). API Gateway endpoints are HTTPS-only.

## Alternatives considered

* **Cognito identity pools (unauthenticated identities)** give each install
  temporary AWS credentials. They don't stop abuse (anyone can get an
  identity), and they add an SDK to the launcher.
* **AWS WAF** with rate-based rules per IP: about $5/month plus per-request
  fees. Worth adding when there's real traffic or the first abuse.
* **Signing presets** (the service signs, the launcher verifies with a
  bundled public key) would protect against a compromised API endpoint.
  Worth it if the service ever serves more than settings.
* **KMS customer-managed keys** for S3: audit trail per key use, $1/month
  per key plus requests. S3-managed keys are enough for scrubbed logs.

## Known gaps

* Coordinated poisoning (many fake installs, each under the cap) could push
  a bad-but-safe config to the top. The allowlist means the worst case is
  a game that doesn't run well, not code execution. Mitigations if needed:
  WAF per-IP limits, weighting by install age, and a manual review flag.
