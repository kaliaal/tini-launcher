"""Synthesise the CDK stack and check the properties the design relies on."""

import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from compat_stack import CompatStack


@pytest.fixture(scope="module")
def template():
    app = cdk.App()
    return Template.from_stack(CompatStack(app, "Test", alert_email="alerts@example.com"))


def test_bucket_is_private_encrypted_and_expires(template):
    template.has_resource_properties("AWS::S3::Bucket", {
        "PublicAccessBlockConfiguration": {"BlockPublicAcls": True, "BlockPublicPolicy": True,
                                           "IgnorePublicAcls": True, "RestrictPublicBuckets": True},
        "BucketEncryption": Match.any_value(),
        "LifecycleConfiguration": {"Rules": [Match.object_like({"ExpirationInDays": 90})]},
    })


def test_table_on_demand_with_pitr_and_ttl(template):
    template.has_resource_properties("AWS::DynamoDB::GlobalTable", {
        "BillingMode": "PAY_PER_REQUEST",
        "TimeToLiveSpecification": {"AttributeName": "expires_at", "Enabled": True},
        "Replicas": [Match.object_like({"PointInTimeRecoverySpecification":
                                        {"PointInTimeRecoveryEnabled": True}})],
    })


def test_api_is_throttled(template):
    template.has_resource_properties("AWS::ApiGatewayV2::Stage", {
        "DefaultRouteSettings": {"ThrottlingRateLimit": 50, "ThrottlingBurstLimit": 100},
    })


def _app_policies(template):
    """Policies attached to the two app functions (not CDK's helper Lambdas)."""
    out = {}
    for name, res in template.find_resources("AWS::IAM::Policy").items():
        if name.startswith(("IngestFn", "PresetsFn")):
            out[name] = res["Properties"]["PolicyDocument"]["Statement"]
    return out


def test_least_privilege(template):
    policies = _app_policies(template)
    actions = {name: sorted(a for st in sts for a in
                            ([st["Action"]] if isinstance(st["Action"], str) else st["Action"]))
               for name, sts in policies.items()}
    ingest = next(v for k, v in actions.items() if k.startswith("IngestFn"))
    presets = next(v for k, v in actions.items() if k.startswith("PresetsFn"))
    assert ingest == ["dynamodb:PutItem", "dynamodb:UpdateItem", "s3:PutObject"]
    assert presets == ["dynamodb:Query"]
    for sts in policies.values():
        for st in sts:
            assert "*" not in json.dumps(st["Action"])
            assert st["Resource"] != "*"


def test_functions_arm_with_log_retention(template):
    template.resource_properties_count_is("AWS::Lambda::Function", {
        "Architectures": ["arm64"], "Runtime": "python3.13"}, 2)
    template.resource_properties_count_is("AWS::Logs::LogGroup", {"RetentionInDays": 30}, 2)


def test_alarms_notify_and_budget_exists(template):
    template.resource_count_is("AWS::CloudWatch::Alarm", 4)
    template.resource_count_is("AWS::Budgets::Budget", 1)
    template.has_resource_properties("AWS::SNS::Subscription", {"Protocol": "email"})


def test_prod_retains_data():
    app = cdk.App()
    t = Template.from_stack(CompatStack(app, "Prod", stage="prod"))
    t.has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Retain"})
    t.has_resource("AWS::DynamoDB::GlobalTable", {"DeletionPolicy": "Retain"})
    t.resource_count_is("AWS::Budgets::Budget", 0)
