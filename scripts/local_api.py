"""LOCAL DEVELOPMENT SERVER — not for deployment.

Runs the real API handler (backend/src/andaaz/api/app.py) against a moto
emulation of DynamoDB + S3, so the frontend can be developed without AWS.
Transcribe and Bedrock are NOT called: the "pipeline" writes a hand-written
fixture transcript and fixture extraction, and every recipe it produces is
tagged `LOCAL_FAKE` (the UI shows a permanent banner).

    backend/.venv/Scripts/python scripts/local_api.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
os.environ.update({"APP_MODE": "local", "AWS_DEFAULT_REGION": "ap-south-1",
                   "AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local"})
for k in ("AWS_PROFILE", "AWS_SESSION_TOKEN"):
    os.environ.pop(k, None)

import boto3  # noqa: E402
from moto.server import ThreadedMotoServer  # noqa: E402

from andaaz.adapters.repo import Repository  # noqa: E402
from andaaz.adapters.storage import MediaStore  # noqa: E402
from andaaz.agents.extractor import FakeExtractor  # noqa: E402
from andaaz.api.app import Services, handler  # noqa: E402
from andaaz.config import Settings  # noqa: E402
from andaaz.domain.states import JobStatus  # noqa: E402
from andaaz.workers import tasks  # noqa: E402

MOTO_PORT = int(os.environ.get("LOCAL_S3_PORT", "5001"))
API_PORT = int(os.environ.get("LOCAL_API_PORT", "8787"))
TABLE, BUCKET = "andaaz-local", "andaaz-media-local"
FIX = ROOT / "tests" / "fixtures"


def setup() -> Services:
    ThreadedMotoServer(ip_address="127.0.0.1", port=MOTO_PORT, verbose=False).start()
    endpoint = f"http://127.0.0.1:{MOTO_PORT}"
    ddb = boto3.resource("dynamodb", endpoint_url=endpoint)
    ddb.create_table(
        TableName=TABLE, BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"}, {"AttributeName": "SK", "AttributeType": "S"}],
    )
    s3 = boto3.client("s3", endpoint_url=endpoint)
    s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    repo, media = Repository(TABLE, client=ddb), MediaStore(BUCKET, client=s3)

    def fake_pipeline(job) -> None:  # labelled stand-in for Step Functions
        def run() -> None:
            try:
                time.sleep(1.5)
                repo.transition_job(job.user_id, job.job_id, JobStatus.TRANSCRIBING)
                time.sleep(2.5)
                media.put_json(f"users/{job.user_id}/jobs/{job.job_id}/transcript/{job.job_id}.json",
                               (FIX / "sample_transcribe_hi.json").read_text(encoding="utf-8"))
                time.sleep(1.0)
                tasks.extract({"user_id": job.user_id, "job_id": job.job_id, "language_code": "hi-IN"},
                              deps=(repo, media, FakeExtractor(str(FIX / "sample_extraction.json"))))
            except Exception as e:  # noqa: BLE001
                print("local pipeline failed:", repr(e))
                repo.transition_job(job.user_id, job.job_id, JobStatus.FAILED, error_code="LOCAL_PIPELINE")
        threading.Thread(target=run, daemon=True).start()
        return f"local:{job.job_id}"

    settings = Settings(app_mode="local", table_name=TABLE, media_bucket=BUCKET,
                        bedrock_model_id=None, state_machine_arn=None, daily_job_quota=100)
    return Services(settings=settings, repo=repo, media=media, start_workflow=fake_pipeline)


SERVICES: Services | None = None


class Handler(BaseHTTPRequestHandler):
    def _do(self) -> None:
        url = urlsplit(self.path)
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode() if length else None
        user = self.headers.get("x-local-user", "local-user")
        if not re.fullmatch(r"[a-z0-9-]{1,32}", user):
            user = "local-user"
        event = {
            "rawPath": url.path,
            "queryStringParameters": dict(parse_qsl(url.query)) or None,
            "body": body,
            "requestContext": {"http": {"method": self.command},
                               "authorizer": {"jwt": {"claims": {"sub": user}}}},
        }
        r = handler(event, services=SERVICES)
        self.send_response(r["statusCode"])
        for k, v in r["headers"].items():
            self.send_header(k, v)
        self.send_header("x-app-mode", "local")
        self.end_headers()
        self.wfile.write(r["body"].encode())

    do_GET = do_POST = do_PATCH = do_DELETE = _do

    def log_message(self, fmt: str, *args: object) -> None:  # no bodies in logs
        sys.stderr.write(f"{self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}\n")


if __name__ == "__main__":
    SERVICES = setup()
    print(json.dumps({"mode": "LOCAL (fixtures, not live AI)", "api": f"http://127.0.0.1:{API_PORT}",
                      "s3_emulator": f"http://127.0.0.1:{MOTO_PORT}"}))
    ThreadingHTTPServer(("127.0.0.1", API_PORT), Handler).serve_forever()
