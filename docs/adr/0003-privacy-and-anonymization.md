# 0003: Privacy and anonymization

**Status:** accepted

## Context

Crash logs are the most useful data the service gets and the most
sensitive: Wine logs contain the macOS user name (in `/Users/<name>` and
`C:\users\<name>`), game paths, and sometimes whatever the game printed.
Hardware details help ranking but can narrow down a person. The full list
of fields is in [docs/cloud/PRIVACY.md](../cloud/PRIVACY.md).

## Decision

1. **Opt-in, two separate switches**, both off by default: sending reports,
   and using community presets. No API URL means no network at all.
2. **Data minimization at the source.** Chip *family* (`apple-m2`), not
   model, core count, memory or serial. macOS major version, Wine
   major.minor. Only the allowlisted, shareable part of the settings.
3. **Scrub twice.** The launcher scrubs the log tail before queueing it.
   The Lambda scrubs again, because the server can't trust any client.
4. **Pseudonymous install id.** A random UUID created on first use,
   unrelated to hardware or account. The server stores only its SHA-256
   hash. It exists for one reason: the per-install daily cap.
   `tini telemetry forget` replaces it and drops the outbox.
5. **Retention limits.** S3 deletes reports after 90 days; DynamoDB keeps
   only counters; idempotency and rate-limit rows expire through TTL.
6. **Strict schema.** Unknown fields are rejected, so a future client
   can't start sending something new without a server change and a review.

## Why

* Opt-in is the honest default for a tool that reads logs from people's
  machines, and it's what makes the feature defensible to users.
* Coarse buckets serve the actual question ("does this work on an M2?")
  without building a fingerprint.
* Why no salt on the hash? Salts protect low-entropy inputs like e-mail
  addresses or phone numbers from dictionary attacks. A random UUID has
  122 bits of entropy; there's no dictionary to try. The hash is there so
  the stored id can't be matched to the file on someone's Mac.

## Costs and limits

* **Regex scrubbing is best effort.** A game could print something
  personal in a format the rules don't recognise. The 90-day expiry and
  private bucket limit the damage; the scrub rules have tests and are
  easy to extend.
* **The API sees IP addresses** to route requests. The app doesn't log or
  store them; API Gateway access logging is deliberately off.
* **Not a formal anonymity guarantee.** Rare combinations (an unusual game
  on an unusual chip) are more identifying. Counters are aggregated, and
  presets are only served once a config has 5 reports.
* **GDPR-style deletion** of one person's reports would need the install
  hash to be indexed in S3; today it's handled by the 90-day expiry.
