#!/usr/bin/env python3
"""Run the AI worker's exact Bedrock call from your own machine.

    pip install -r cloud/requirements-dev.txt
    python3 cloud/scripts/check_bedrock.py                 # bedrock-mantle, like the worker
    python3 cloud/scripts/check_bedrock.py --runtime       # also try bedrock-runtime Converse
    python3 cloud/scripts/check_bedrock.py --model anthropic.claude-haiku-4-5

Uses your normal AWS credentials (AWS_PROFILE, `aws login`, ...), the same
SDK version, model id, prompt, schema and output checks as the Lambda, on
a hand-written sample log. One request costs a fraction of a cent. Nothing
is written to the service's table.

It prints how long each step took and, on failure, the HTTP status, the
error and what it usually means.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lambda"))

SAMPLE_LOG = (
    "0024:fixme:ntdll:NtQuerySystemInformation info_class 0x99\n"
    "0024:err:seh:call_stack_handlers invalid frame 0x7ffe1234 (0x7ffe0000-0x7fff0000)\n"
    "0024:err:seh:NtRaiseException Exception frame is not in stack limits => unable to "
    "dispatch exception.\n"
)

HINTS = {
    401: "credentials weren't accepted: run `aws login` again, check AWS_PROFILE",
    403: "no permission: model access for this model isn't granted in this region, "
         "or an IAM/SCP policy denies bedrock-mantle:CreateInference",
    404: "model id not served on this endpoint in this region: try --model with "
         "another id, or --runtime to compare",
    400: "the endpoint rejected the request body: send the printed error to Claude",
    429: "throttled or quota is 0 for this model: check Service Quotas for Bedrock",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    ap.add_argument("--model", default="anthropic.claude-haiku-5-5")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--runtime", action="store_true",
                    help="also call the same model through bedrock-runtime Converse (boto3)")
    args = ap.parse_args()

    os.environ.update({"AWS_REGION": args.region, "AI_MODEL_ID": args.model,
                       "AI_CALL_TIMEOUT_S": str(args.timeout), "AI_MAX_RETRIES": "0"})

    import boto3

    t = time.monotonic()
    ident = boto3.client("sts", region_name=args.region).get_caller_identity()
    print(f"identity  {ident['Arn']}  ({time.monotonic() - t:.1f}s)")
    print(f"region    {args.region}\nmodel     {args.model}\n")

    from compat import ai, signature

    excerpt = signature.excerpt(SAMPLE_LOG)
    print("== bedrock-mantle (what the Lambda uses) ==")
    t = time.monotonic()
    ok = True
    try:
        answer = ai.diagnose(excerpt)
        print(f"\nOK in {time.monotonic() - t:.1f}s")
        print(json.dumps(answer, indent=2))
    except (ai.Unavailable, ai.Transient, ai.Rejected) as e:
        ok = False
        print(f"\nFAILED after {time.monotonic() - t:.1f}s: {type(e).__name__}: {e}")
        status = getattr(e.__cause__, "status_code", None)
        if status in HINTS:
            print(f"hint: {HINTS[status]}")
        elif isinstance(e, ai.Transient) and "timeout" in str(e):
            print("hint: no answer within the timeout. Try --timeout 90 to see if it is just "
                  "slow, and --runtime to compare with the other Bedrock endpoint")

    if args.runtime:
        print("\n== bedrock-runtime Converse (for comparison) ==")
        rt = boto3.client("bedrock-runtime", region_name=args.region)
        for model in (args.model, "us." + args.model):
            t = time.monotonic()
            try:
                res = rt.converse(modelId=model, messages=[{"role": "user", "content": [
                    {"text": "Reply with the single word: ok"}]}],
                    inferenceConfig={"maxTokens": 300})
                text = res["output"]["message"]["content"][0].get("text", "")
                print(f"{model}: OK in {time.monotonic() - t:.1f}s -> {text.strip()[:60]!r}")
            except Exception as e:  # noqa: BLE001 - a diagnostic: show whatever happened
                print(f"{model}: FAILED after {time.monotonic() - t:.1f}s: "
                      f"{type(e).__name__}: {str(e)[:300]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
