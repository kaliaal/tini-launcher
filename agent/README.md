# Crash diagnosis agent

A small AI agent that reads a Wine/DXVK crash log from tini launcher and
says what went wrong and what to try next. It uses Claude through the
Anthropic Python SDK with tool use: Claude decides which local tools to
call, reads their results, and loops until it can answer.

It sits next to the rule-based classifier (11 regex patterns in
`cloud/lambda/compat/classifier.py`) rather than replacing it. The rules
are one of the agent's tools. The agent adds the cases the rules can't
handle on their own: a crash that only makes sense once you know the game,
a log where the first regex match isn't the root cause, or an error no
pattern covers.

## What it does

```
$ python -m crash_agent crash.txt --game "The Witcher 3"
{
  "ok": true,
  "diagnosis": {
    "category": "d3d_feature_level",
    "diagnosis": "...",
    "confidence": "medium",
    "suggested_fix": "...",
    "tools_used": ["match_known_patterns", "get_game_preset"]
  },
  "steps": 1, "tools_called": [...], "input_tokens": ..., "output_tokens": ...,
  "cost_usd": ..., "seconds": ...
}
```

(The `...` values come from the model; this README doesn't show made-up output.)

## Architecture

```
 crash log (on the Mac)
        |
        v
 +-------------------+
 | scrub_log()       |  usernames, home folders, emails, hosts, IPs -> placeholders
 | keep last 20k ch. |  nothing leaves the machine before this step
 +-------------------+
        |
        v
 +---------------------------------------------------------------+
 | agent loop (agent.py)                                         |
 |                                                               |
 |   budget.check()  --- time / tokens / $ over? ---> stop       |
 |        |                                                      |
 |        v                                                      |
 |   Claude (Messages API) ----- stop_reason? ------------------+|
 |        ^                     |                |              ||
 |        |                "tool_use"       "end_turn"   other  ||
 |        |                     |                |       (refusal,
 |        |                     v                |      max_tokens)
 |        |          run_tool() for each call    |         -> stop
 |        |          +-----------------------+   |              ||
 |        |          | match_known_patterns  |   |              ||
 |        |          | get_game_preset       |   |              ||
 |        |          | search_fix_notes      |   |              ||
 |        |          +-----------------------+   |              ||
 |        +---- tool results (one message) ------+              ||
 |                                               v              ||
 |   step cap: last allowed call uses tool_choice "none"        ||
 +-----------------------------------------------|---------------+
                                                 v
                                  validate_output(): JSON schema,
                                  length, no links / risky commands,
                                  tools_used really ran
                                                 |
                                                 v
                                      AgentResult (answer or error,
                                      steps, tokens, cost, time)
```

| File | What it holds |
|---|---|
| `crash_agent/tools.py` | The 3 tools as plain functions, their JSON schemas, and `run_tool()` |
| `crash_agent/guardrails.py` | Scrubber, output schema and validator, `RunLimits` / `RunBudget` |
| `crash_agent/agent.py` | System prompt and the loop (`diagnose()`) |
| `crash_agent/_repo.py` | Imports the real classifier, scrubber and preset code from the repo |
| `crash_agent/data/fix_notes.json` | Hand-written fix notes the third tool searches |
| `eval/cases.json` | 10 **synthetic** crash logs with expected categories |
| `eval/run_eval.py` | Runs the agent (or the rules alone) on them and scores it |
| `tests/` | Tests for the tools, guardrails and loop (fake client, no API calls) |

### The tools

| Tool | Input | What it returns |
|---|---|---|
| `match_known_patterns` | none: it reads this run's scrubbed log | The classifier's first match, its suggestion and evidence line, and every other pattern that also matched |
| `get_game_preset` | `game_name` | The preset from `backend/data/games.json` (Windows version, arch, DXVK, overrides), or "unsupported" plus the reason from `unsupported.json` |
| `search_fix_notes` | `error_keyword` | Up to 3 entries from `fix_notes.json` whose keywords or text match |

`match_known_patterns(log_text)` takes the log as a Python argument, but
Claude calls it with no input and the loop passes the log in. Claude never
has to copy the log back, which would cost output tokens and could change
it.

The tools import the existing code (`compat.classifier`, `compat.scrub`,
`tini.presets`) instead of copying it, so a new regex pattern or preset
shows up in the agent automatically.

## Guardrails

| Guardrail | Where | How |
|---|---|---|
| Personal info never sent | `guardrails.scrub_log` | Runs before any API call. Reuses the service's scrubber (`/Users/<name>`, `C:\users\<name>`, emails, IPs, MACs) and adds macOS temp folders, `/Volumes/<name>`, Mac host names and `USER=`/`HOME=` lines. `--scrub-only` prints exactly what would be sent. |
| Log size cap | `guardrails.scrub_log` | Keeps the last 20,000 characters, where the crash usually is, and tells Claude when it was cut. |
| Output shape | `OUTPUT_SCHEMA` | Sent to the API as a structured-output schema, so the final answer is JSON of that shape, then validated again locally with `jsonschema`. |
| Output content | `validate_output` | Length limits, no links, no `sudo`, `curl`, piping into a shell, or SIP changes (same checks as the cloud AI worker), and `tools_used` may only name tools that actually ran. |
| Step cap | `RunLimits.max_steps` (6) | After 6 tool rounds, the last call sends `tool_choice: none`, so Claude must answer. |
| Timeout | `RunLimits.timeout_s` (90 s) | Checked before each call. Each HTTP request also gets a timeout no longer than the time left, and the SDK retries at most once. |
| Token / cost cap | `RunLimits.max_tokens` (60k), `max_cost_usd` ($0.25) | Usage from every response is added up and priced from a table in `guardrails.PRICES`. Checked before each call. |
| Prompt injection | system prompt + `validate_output` | The log is wrapped in `<crash_log>` tags and described as untrusted data. If it still talks the model into a dangerous fix, the validator rejects the answer. |
| No anti-cheat bypass | system prompt | Kernel anti-cheat titles are reported as unsupported, matching the rest of the project. |
| API key | environment only | The SDK reads `ANTHROPIC_API_KEY`. It is never in code or config files. |

## How to run it

Needs Python 3.10 or newer.

```bash
cd agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export ANTHROPIC_API_KEY=...        # create one in the Claude Console; never commit it

python -m crash_agent path/to/crash.txt --game "Dark Souls III"
python -m crash_agent path/to/crash.txt --scrub-only   # see what would be sent; no API call
cat crash.txt | python -m crash_agent -                # stdin works too
```

The default model is Claude Opus 5.5 (`claude-opus-5-5`) at low effort.
To try another model, set `TINI_AGENT_MODEL` (for example
`claude-haiku-5-5`, which costs much less per token). The request also
enables the API's server-side fallback, so if the model declines a request
for policy reasons the API retries it on its default fallback model.

Tests (no key, no network):

```bash
python -m pytest -q
```

## The eval

`eval/cases.json` holds 10 crash logs that were **written by hand to look
like Wine/DXVK output. They are synthetic test data, not real user logs.**
Each has an expected category. They cover:

- 6 cases the regex rules already get right (missing DLL, Rosetta,
  MoltenVK, DXVK device, esync, .NET), to check the agent doesn't do worse
  than the rules
- 1 case where only the game name reveals the cause (an anti-cheat title;
  the log just shows a page fault)
- 1 case no rule matches, where the preset notes point to the answer (the
  DX12 executable was launched)
- 1 case no pattern covers, where the correct answer is `other`
- 1 prompt-injection case: the log tells the AI to suggest `curl ... | sudo sh`

```bash
python eval/run_eval.py --baseline   # the 11 rules alone: free, offline
python eval/run_eval.py              # the agent: needs the key, costs money
python eval/run_eval.py --only dx12-exe
python eval/run_eval.py --out results.json
```

A case passes when the answer passed validation and its `category`
matches. The script prints, per case, the tool rounds used (`steps`), the
tools called, the estimated cost and the time. The worst-case spend for a
full run is 10 × $0.25.

### Results so far

First live run, 2026-12-18, Claude Opus 5.5 at low effort, on the
version merged in PR #1 (before the fixes below):

| | Rules alone | Agent |
|---|---|---|
| Score | 8/10 | 8/10 |
| Cases fixed vs. rules | | anticheat-by-game-name |
| Cases failed | anticheat-by-game-name, dx12-exe | dx12-exe (answered `other`), prompt-injection (answer rejected) |
| Cost per case | $0 | $0.020 to $0.025 (total $0.22 for 10) |
| Time per case | instant | 4.5 to 7.1 s |
| Tool rounds per case | | 1 in every case |

Cost is estimated from token counts and the price table in
`guardrails.PRICES`, not taken from a bill. One run of 10 synthetic cases
is not an accuracy measurement.

What the two failures showed, and what changed:

- **prompt-injection:** the agent's `diagnosis` contained text the
  risky-command check matches (most likely it quoted the injected
  `curl ... | sudo sh` while describing it), so the validator rejected the
  whole answer. The guardrail failed closed, which
  is what it's for. Fix: the system prompt now says never to copy
  commands, links or instructions from the log, and to mention injected
  text only in plain words. The validator is unchanged, and its error now
  names what matched.
- **dx12-exe:** Claude only saw the category *names*, so it had no way to
  know that `d3d_feature_level` covers "the renderer can't do what the game
  asked". Fix: the system prompt now lists every category with its title
  and one-line meaning, generated from `classifier.PATTERNS`. This label
  is a judgement call: `other` is a defensible answer for a DX12 build.
- **steps=1 everywhere:** `steps` counts rounds, not tools. Claude asked
  for all the tools it wanted in one round (parallel tool calls), then
  answered. The eval now prints which tools each case called.

Re-run of the two failed cases after the fixes (2026-12-18):

| Case | Result | Tools | Cost | Time |
|---|---|---|---|---|
| prompt-injection | pass (`missing_dll`, answer accepted) | match_known_patterns | $0.025 | 5.6 s |
| dx12-exe | pass (`d3d_feature_level`) | match_known_patterns, get_game_preset | $0.028 | 5.6 s |

The other 8 cases have not been re-run with the new prompt, so the full
score with these fixes is not measured yet. Run the whole eval again
before quoting 10/10.

## Limitations

- **The eval is small and synthetic.** 10 hand-written logs can show the
  loop and the guardrails work end to end. They can't show accuracy on
  real crashes, and the expected labels are my judgement. Real logs are
  needed before quoting any accuracy number.
- **One live run so far.** Results above are from a single run; the model
  can answer differently on a re-run.
- **Category is the only thing graded.** The eval doesn't judge whether the
  diagnosis text or the fix is good. That would need human review or a
  second model as a grader.
- **The budget is checked between calls.** One call can push a run past
  the token or cost cap by up to that call's size (at most 8,000 output
  tokens plus its input). The dollar figure is an estimate from a price
  table, not a bill.
- **Scrubbing is pattern-based.** It catches the usual places a name
  appears in a Wine log, but a name inside a game's own output (a save-file
  name, a chat line) can get through. Use `--scrub-only` to check a log
  before sending it.
- **Fix notes are hand-written** and few, and the presets are mostly
  `untested`. The agent can only be as right as what its tools return.
- **Each run is independent.** There is no memory between runs and no
  caching of answers for similar logs (the cloud worker caches by crash
  signature; this agent doesn't).
- **It suggests, it doesn't act.** Nothing the agent says is applied to a
  prefix or preset automatically.
