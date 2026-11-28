import os
import sys
from pathlib import Path

import pytest

CLOUD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLOUD / "lambda"))
sys.path.insert(0, str(CLOUD / "infra"))

# Fake credentials so boto3 never reaches a real account.
for key, val in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_SESSION_TOKEN": "testing", "AWS_DEFAULT_REGION": "us-east-1"}.items():
    os.environ[key] = val


@pytest.fixture
def aws(monkeypatch):
    """Moto-backed table and bucket shaped like the CDK stack's."""
    import boto3
    from moto import mock_aws

    from compat import handlers

    with mock_aws():
        ddb = boto3.client("dynamodb")
        ddb.create_table(
            TableName="compat",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                       {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                  {"AttributeName": "sk", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="reports")
        monkeypatch.setenv("TABLE_NAME", "compat")
        monkeypatch.setenv("BUCKET_NAME", "reports")
        handlers._clients.clear()
        yield type("Aws", (), {"ddb": ddb, "s3": s3})
        handlers._clients.clear()


@pytest.fixture
def ai_on(aws, monkeypatch):
    """The aws fixture plus the AI diagnosis queue, switched on."""
    import boto3

    sqs = boto3.client("sqs")
    url = sqs.create_queue(QueueName="diagnose")["QueueUrl"]
    monkeypatch.setenv("AI_DIAGNOSIS", "on")
    monkeypatch.setenv("DIAGNOSE_QUEUE_URL", url)
    aws.sqs, aws.queue_url = sqs, url
    return aws
