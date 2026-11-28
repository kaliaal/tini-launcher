#!/usr/bin/env python3
"""CDK entry point.

    cdk deploy                                   # dev stage, no e-mail alerts
    cdk deploy -c alertEmail=you@example.com     # alarms + budget e-mail you
    cdk deploy -c stage=prod                     # keep data on `cdk destroy`
    cdk deploy -c aiDiagnosis=true               # AI fallback for unknown crashes
                                                 # (run cloud/scripts/build_ai_layer.sh first)
    cdk deploy -c aiDiagnosis=true -c aiDailyCap=50

Region and account come from your AWS CLI profile (CDK_DEFAULT_*).
"""

import os

import aws_cdk as cdk

from compat_stack import CompatStack

app = cdk.App()
stage = app.node.try_get_context("stage") or "dev"
CompatStack(
    app,
    f"TiniCompat-{stage}",
    stage=stage,
    alert_email=app.node.try_get_context("alertEmail") or "",
    monthly_budget_usd=float(app.node.try_get_context("monthlyBudgetUsd") or 10),
    ai_diagnosis=str(app.node.try_get_context("aiDiagnosis") or "false").lower() == "true",
    ai_daily_cap=int(app.node.try_get_context("aiDailyCap") or 100),
    ai_model_id=app.node.try_get_context("aiModelId") or "anthropic.claude-haiku-5-5",
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
                        region=os.environ.get("CDK_DEFAULT_REGION")),
)
cdk.Tags.of(app).add("project", "tini-launcher")
app.synth()
