"""Run the crash diagnosis agent on the synthetic eval cases and score it.

    python eval/run_eval.py              # the agent (needs ANTHROPIC_API_KEY, costs money)
    python eval/run_eval.py --baseline   # the 11 regex rules alone (free, offline)
    python eval/run_eval.py --only dx12-exe --model claude-haiku-5-5

A case counts as correct when the agent's "category" equals the expected
one and its answer passed validation. The cases are SYNTHETIC: a score
here shows the agent works end to end, not how accurate it is on real logs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from crash_agent import agent, guardrails, tools  # noqa: E402

CASES_PATH = Path(__file__).parent / "cases.json"


def load_cases(only: str | None) -> list[dict]:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    if only:
        cases = [c for c in cases if c["id"] == only]
        if not cases:
            sys.exit(f"no case with id {only!r}")
    return cases


def run_baseline(case: dict) -> dict:
    """What tini's rules say without any model. 'unknown' counts as 'other'."""
    log, _ = guardrails.scrub_log(case["log"])
    pattern = tools.match_known_patterns(log)["pattern"]
    return {"category": "other" if pattern == "unknown" else pattern, "error": None}


def run_agent(case: dict, model: str | None) -> dict:
    result = agent.diagnose(case["log"], game=case.get("game"), model=model)
    return {
        "category": result.diagnosis["category"] if result.ok else None,
        "confidence": result.diagnosis["confidence"] if result.ok else None,
        "error": result.error,
        "steps": result.steps,
        "tools": result.tools_called,
        "cost_usd": result.cost_usd,
        "seconds": result.seconds,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline", action="store_true",
                        help="score the regex rules alone; no API calls")
    parser.add_argument("--model", help="override the model (default: TINI_AGENT_MODEL "
                                        f"or {agent.DEFAULT_MODEL})")
    parser.add_argument("--only", help="run one case by id")
    parser.add_argument("--out", help="also write the per-case results to this JSON file")
    args = parser.parse_args()

    cases = load_cases(args.only)
    mode = "rules only (baseline)" if args.baseline else "agent"
    print(f"SYNTHETIC eval, {len(cases)} cases, mode: {mode}")
    if not args.baseline:
        worst = len(cases) * guardrails.RunLimits().max_cost_usd
        print(f"Spend is capped at ${guardrails.RunLimits().max_cost_usd:.2f} per case "
              f"(at most ${worst:.2f} for this run).")
    print()

    rows = []
    for case in cases:
        got = run_baseline(case) if args.baseline else run_agent(case, args.model)
        got["id"] = case["id"]
        got["expected"] = case["expected_category"]
        got["correct"] = got["category"] == case["expected_category"]
        rows.append(got)

        mark = "PASS" if got["correct"] else "FAIL"
        line = f"{mark}  {case['id']:<24} expected={got['expected']:<18} got={got['category']}"
        if not args.baseline:
            line += (f"  steps={got['steps']} tools={','.join(got['tools']) or '-'}"
                     f" ${got['cost_usd']:.4f} {got['seconds']}s")
        if got["error"]:
            line += f"  error: {got['error']}"
        print(line)

    correct = sum(r["correct"] for r in rows)
    print(f"\nScore: {correct}/{len(rows)} correct")
    if not args.baseline:
        total_cost = sum(r["cost_usd"] for r in rows)
        errors = sum(1 for r in rows if r["error"])
        avg_steps = sum(r["steps"] for r in rows) / len(rows)
        print(f"Runs with errors: {errors}   avg tool steps: {avg_steps:.1f}   "
              f"total cost: ${total_cost:.4f} (estimated from token counts)")

    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 0 if correct == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
