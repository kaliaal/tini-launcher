# What the launcher sends, and what it doesn't

Both sharing options are **off by default** and need an API URL, so a fresh
install never contacts the network. They are separate switches in
Settings: you can use community presets without sending anything back
(the preset request carries only the game id and chip family).

## A launch report, field by field

| Field | Example | Why |
|---|---|---|
| `report_id` | random UUID | lets the service ignore a retried report |
| `install_id` | random UUID made on first use | per-install daily cap; stored only as a SHA-256 hash |
| `game_id` | `skyrim-se` | which game |
| `config` | Windows version, arch, DXVK on/off, DLL overrides, allowlisted env vars | what's being scored |
| `chip` | `apple-m2` | scores are per chip family. No Pro/Max/Ultra, core count, memory or serial |
| `macos` | `15` | major version only |
| `wine` | `9.0` | major.minor only |
| `dxvk_version` | `2.6.2` | bundled DXVK version |
| `outcome`, `exit_code`, `duration_s` | `crash`, `5`, `12` | did it work |
| `log_tail` | last 32,000 characters of the game's log | crash diagnosis |

The log tail is scrubbed on the Mac and again by the service: home folder
names (`/Users/<you>`, `C:\users\<you>`), e-mail addresses, IP addresses
and MAC addresses are replaced with placeholders.

## Never sent

The `.exe` path or your file names (they're inside your home folder and
are scrubbed), your user name, hardware serials, IP address as a stored
field (API Gateway sees it to route the request; the app doesn't store
it), which other games you have, or anything about games you don't launch.

## On the server

* Reports in S3 are private, encrypted, HTTPS-only, and deleted after 90
  days.
* DynamoDB keeps only counters per game + chip + config. The idempotency
  and rate-limit rows expire through TTL after 7 and 2 days.
* The install id is stored as a SHA-256 hash. Because the id is a random
  UUID (122 random bits), it can't be guessed back from the hash, and the
  hash can't be tied to a person.

## AI crash diagnosis (only if the service runs it)

The operator can deploy the service with AI diagnosis on (it's off by
default). Then, for a crash none of the rules recognise, the service sends
an **excerpt** of the already-scrubbed log (error lines plus the last 15
lines, at most 6,000 characters, scrubbed a third time and with long
tokens such as keys removed) to Claude Haiku 5.5 on Amazon Bedrock.

* The excerpt goes with nothing else: no install id, report id, game id,
  settings, chip or versions.
* It stays inside the service's AWS account: the call is to Bedrock in the
  same region, signed with the function's IAM role. Claude in Amazon
  Bedrock runs on AWS-managed infrastructure that Anthropic staff can't
  access; how AWS handles prompts is described in
  [Data protection in Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html).
* The queue message holding the excerpt is encrypted and deleted after
  processing (at most 1 day; 4 days if it fails into the dead-letter
  queue). The cache stores the model's answer, not the excerpt.
* The answer is shown as "AI, unverified" and never changes your settings.

## Your controls

```sh
python3 -m tini telemetry status     # what's on, how many reports are queued
python3 -m tini telemetry forget     # delete queued reports and get a new install id
python3 -m tini community clear GAME # forget a cached community preset
```

Turning the setting off stops new reports immediately. Reports already in
the outbox stay there until `forget` or until they're sent.
