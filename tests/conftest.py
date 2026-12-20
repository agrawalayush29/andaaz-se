import os

import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

from andaaz.adapters.repo import Repository  # noqa: E402
from andaaz.adapters.storage import MediaStore  # noqa: E402
from andaaz.api.app import Services  # noqa: E402
from andaaz.config import Settings  # noqa: E402

TABLE, BUCKET = "andaaz-test", "andaaz-media-test"


@pytest.fixture
def aws():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="ap-south-1")
        ddb.create_table(
            TableName=TABLE, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"},
                                  {"AttributeName": "SK", "AttributeType": "S"}],
        )
        s3 = boto3.client("s3", region_name="ap-south-1")
        s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        yield ddb, s3


@pytest.fixture
def services(aws):
    ddb, s3 = aws
    started = []
    svc = Services(
        settings=Settings(app_mode="aws", table_name=TABLE, media_bucket=BUCKET,
                          bedrock_model_id="test-model", state_machine_arn="arn:aws:states:ap-south-1:1:stateMachine:x"),
        repo=Repository(TABLE, client=ddb),
        media=MediaStore(BUCKET, client=s3),
        start_workflow=lambda job: started.append(job.job_id) or f"arn:exec:{job.job_id}",
    )
    svc.started = started  # type: ignore[attr-defined]
    return svc
