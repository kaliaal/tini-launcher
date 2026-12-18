# Changelog

## Unreleased: crash diagnosis agent

### Changed (after the first live eval run)
* First live run on the 10 synthetic cases: 8/10, about $0.02 and 5 to 7 s
  per case. After the fixes below: 10/10, about $0.026 per case, $0.26 in
  total (details in agent/README.md).
* System prompt lists each category's meaning (generated from the
  classifier), so labels like `d3d_feature_level` aren't guesses from the
  name alone.
* System prompt forbids copying commands, links or instructions from the
  log into the answer. The prompt-injection case failed because the
  diagnosis quoted the injected command, which the validator rejected.
* Validator errors name the text that matched; the eval prints the tools
  each case called.

### Added
* `agent/`: a small tool-using agent on the Anthropic API (Python SDK,
  Claude Opus 5.5 by default). Claude reads a scrubbed crash log and calls
  three local tools: the existing 11-pattern classifier, the preset
  library, and a fix-notes file. It loops until it can answer, then
  returns JSON (category, diagnosis, confidence, suggested_fix, tools_used).
* Guardrails: log scrubbing before any call, structured-output schema plus
  local validation (no links or risky commands, tools_used must have run),
  a 6-step cap, a 90 s timeout and a token/cost cap per run.
* 10 synthetic eval cases and `agent/eval/run_eval.py` (`--baseline`
  scores the rules alone: 8/10). 48 tests with a fake client; CI job.

## 2.4.1 (2026-11-28): AI diagnosis worker no longer times out silently

### Fixed
* The diagnose worker's Bedrock client could wait up to 60 s (20 s x 3
  attempts) inside a 30 s Lambda, so Lambda killed it before it logged or
  recorded anything and diagnoses stayed "pending". Now: 15 s per attempt
  (3 s to connect), 1 SDK retry, 60 s Lambda timeout, one message per
  invocation, a check that enough time is left before each call, and
  "unavailable" with the reason after the last SQS receive.
* CI: Python 3.9 job on `ubuntu-24.04` (26.04 has no 3.9 build), no
  fail-fast, actions on their Node 24 releases (v7).

### Added
* Logs around every Bedrock call: start, end, duration, stop reason,
  request id, tokens, and the error class and status on failure.
* `cloud/scripts/check_bedrock.py`: runs the worker's exact call from your
  machine with your credentials, optionally compares with bedrock-runtime
  Converse, and explains the common errors.

## 2.4.0 (2026-11-28): AI diagnosis for unknown crashes (opt-in)

### Added
* Compatibility service: when none of the 11 crash patterns match, the
  service can ask Claude Haiku 5.5 on Amazon Bedrock for a likely cause
  and fix. Off unless deployed with `-c aiDiagnosis=true`.
  * Asynchronous: ingest queues the crash on SQS and answers "pending";
    a worker calls Bedrock through the Anthropic SDK's
    `AnthropicBedrockMantle` client and caches the answer in DynamoDB.
  * Cached per crash signature (error lines with addresses, thread ids
    and numbers normalised), so each distinct failure costs one call.
  * Guardrails: scrubbed excerpt only (max 6,000 characters), log fenced
    as untrusted data, JSON-schema output, server-side checks (no links,
    no fetch-and-run commands, presets from an allowlist), never applied
    automatically.
  * Cost guards: daily call cap (default 100), at most 2 concurrent
    workers, no retries for refusals or config errors, DLQ with alarm.
  * `GET /v1/diagnoses/{signature}`; dashboard widgets for calls, tokens,
    outcomes and cache use.
* `cloud/scripts/build_ai_layer.sh` builds the SDK layer for Lambda arm64.
* Launcher: fetches a pending AI diagnosis (at most once a minute) and
  shows it as "AI, unverified". Settings text explains when this happens.
* ADR 0006, cost add-on table (`cost_estimate.py --ai`), deploy steps for
  Bedrock model access.

## 2.3.0 (2026-11-28): 105 presets, Wine without Homebrew, Rosetta status

### Added
* 75 more game presets (105 in total, 99 games plus 6 generic recipes),
  including GTA IV and GTA V Legacy Story Mode. All marked untested.
* `scripts/install-wine.sh`: installs Gcenx's Wine 11.0 build straight
  from GitHub with a pinned SHA-256, because Homebrew disabled its
  `wine-stable` cask. `setup-macos.sh` uses it.
* Compatibility page: Rosetta 2 installed or not, the Wine build's CPU
  architecture (read from its Mach-O header), and an explanation of
  macOS's "will not open in macOS 28" warning for your macOS version.
* README section on Apple Silicon and Rosetta 2.

### Changed
* The unsupported entry is now "GTA Online" only (BattlEye).
* Wine discovery also finds Wine 11's single `wine` binary in the Devel,
  Staging and `~/Applications` app bundles.

## 2.2.0 (2026-11-28): martini theme

### Changed
* GUI restyled with a martini dinner-party theme: midnight background with a faint
  art-deco pattern, frosted-glass cards, chrome menu pills (the original
  slate-to-silver gradient), olive-green actions, lemon highlights.
* Animated splash: the glass fills, the olive drops in, a lemon wheel lands
  on the rim. Respects "reduce motion" in macOS accessibility settings.
* Menu bar with the tini glass as a brand mark; Exit moved to the right.
* Library shows the preset count and a "Pick a game" panel before anything
  is selected. Compatibility and Settings content sits in cards.
* New SVG art: martini glass, lemon wheel, olive on a pick, deco pattern
  (`gui/assets/README.md` says how to swap in PNGs).
* Window background is dark from the first frame (no white flash).

### Fixed
* `scripts/setup-macos.sh` no longer runs `npm ci` when Electron's package
  is already installed, so a working Electron is not wiped on re-run.
* New `scripts/install-electron.sh` (`npm run fix-electron`): when npm's
  Electron download is blocked or half-done (Node 26), downloads the right
  darwin-arm64/x64 release, verifies its SHA-256 and installs it. Run
  automatically by `setup-macos.sh`.

## 2.1.0 (2026-11-27): community compatibility service

### Added
* Opt-in community compatibility service on AWS (`cloud/`): API Gateway
  HTTP API, two arm64 Python Lambdas, a single DynamoDB table, a private
  S3 bucket, CloudWatch dashboard and alarms, optional budget alert, all
  in one CDK stack.
* Crash classification into 11 failure patterns with suggested fixes.
* Settings ranked per game, per chip family, by Wilson score lower bound.
* Launcher: "Send anonymous launch results" and "Use community presets"
  (both off by default), outbox with retries, detached watcher that
  reports the exit, last launch and likely cause in the Library.
* `tini telemetry status|flush|forget|last` and `tini community show|refresh|clear`.
* `cloud/local_server.py` to run the service locally against moto.
* Docs: cloud architecture, deploy guide, cost estimate, privacy,
  design decision records.
* GitHub Actions CI.
* GTA V / GTA Online listed as unsupported (BattlEye).

## 2.0.0 (2026-11-27): rebuild

Rebuilt after most of the project was lost. Recovered: the Electron GUI
(main, preload, renderer, settings, style), `system_info.c`, the Python
`system_info.py`, and the DXVK 2.6.2 DLLs.

### Added
* Python package `backend/tini` with a CLI (`python3 -m tini`) and JSON
  output for the GUI.
* Game library of 30 presets (24 titles + 6 generic recipes) with
  validation and a user override file.
* Prefix management: shared prefixes per architecture, per-game prefixes on
  request, state tracking so unchanged settings are never re-applied.
* DXVK install/uninstall/status with PE-header architecture checks and
  checksum-based idempotent copies.
* `native/tini_helper.c`: sysctl-based system info (incl. Rosetta detection)
  and a detached launcher that raises the fd limit for esync.
* `native/win/system_info.c` reworked: JSON output, real Windows version via
  `RtlGetVersion`, Wine detection, DXVK-vs-builtin check; no forced pause.
* GUI: searchable library with status badges, per-game detail panel,
  remembered exe paths, streamed launch log, Compatibility page, more
  settings (DXVK HUD, Wine and Python paths), working Exit.
* `scripts/setup-macos.sh`, pytest suite, docs.

### Changed
* GUI security: `contextIsolation` + `sandbox` on, `webSecurity` back on,
  Content-Security-Policy on every page.
* Backend is spawned with an argument array instead of a shell string, which
  fixes command injection through exe paths and breakage on paths with
  quotes.

### Removed
* Fortnite and Valorant presets and the registry rewriting of CPU and
  Windows identity values. Both games use anti-cheat that can't run under
  Wine, and disguising the system to get around it breaks their terms of
  service. They're now listed as unsupported, with the reason. See
  docs/ANTI_CHEAT.md.
