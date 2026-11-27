#!/usr/bin/env python3
"""CDK entry point.

    cdk deploy                                   # dev stage, no e-mail alerts
    cdk deploy -c alertEmail=you@example.com     # alarms + budget e-mail you
    cdk deploy -c stage=prod                     # keep data on `cdk destroy`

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
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
                        region=os.environ.get("CDK_DEFAULT_REGION")),
)
cdk.Tags.of(app).add("project", "tini-launcher")
app.synth()
