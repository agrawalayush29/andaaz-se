"""LIVE-AWS DEV SERVER — the localhost app backed by real AWS services.

Runs the real API handler on localhost (no Cognito: a fixed dev user) against the
*deployed* DynamoDB table and S3 bucket, and runs the pipeline locally with real
calls to Amazon Transcribe (hi-IN) and Amazon Bedrock (via Strands Agents).

If Bedrock refuses the call (for example, a new account that is not yet allowed
to invoke models), the error is logged and a hand-written sample extraction from
tests/fixtures is used instead. That recipe is tagged LOCAL_FAKE and the UI labels
it. Every real AWS call is written to an in-memory log served at /api/__devlog.

    AWS_PROFILE=andaaz MEDIA_BUCKET=... TABLE_NAME=... \
      backend/.venv/Scripts/python scripts/live_aws_api.py [--sample tests/fixtures/x.json]
"""
from __future__ import annotations

import argparse
import collections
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
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ["APP_MODE"] = "local"  # only means "not inside Lambda"; services below are real AWS

import boto3  # noqa: E402

from andaaz.adapters.repo import Repository  # noqa: E402
from andaaz.adapters.storage import MediaStore  # noqa: E402
from andaaz.agents.extractor import BedrockStrandsExtractor, FakeExtractor  # noqa: E402
from andaaz.api.app import Services, handler  # noqa: E402
from andaaz.config import Settings  # noqa: E402
from andaaz.domain.states import JobStatus  # noqa: E402
from andaaz.workers import tasks  # noqa: E402

LOG: collections.deque[dict] = collections.deque(maxlen=200)
_lock = threading.Lock()


def log(service: str, msg: str) -> None:
    with _lock:
        LOG.append({"t": time.time(), "svc": service, "msg": msg})
    print(f"[{service}] {msg}", flush=True)


class LoggedFallbackExtractor:
    """Try Bedrock for real; if the account may not invoke it, say so and use the labelled sample."""

    def __init__(self, model_id: str, region: str, sample: Path) -> None:
        self.bedrock = BedrockStrandsExtractor(model_id, region=region)
        self.sample = FakeExtractor(str(sample))
        self.model_id = model_id

    def extract(self, transcript):
        log("Bedrock", f"Strands Agent → InvokeModel {self.model_id} ({len(transcript.segments)} segments)")
        try:
            r = self.bedrock.extract(transcript)
            log("Bedrock", "structured output received")
            return r
        except Exception as e:  # noqa: BLE001
            reason = str(e).split("\n")[0][:110]
            log("Bedrock", f"refused: {reason}")
            log("Sample", "using labelled sample extraction (LOCAL_FAKE) for this account")
            self.model_id = self.sample.model_id
            raise _UseSample from e


class _UseSample(Exception):
    pass


def setup(sample: Path) -> Services:
    region = os.environ["AWS_DEFAULT_REGION"]
    table, bucket = os.environ["TABLE_NAME"], os.environ["MEDIA_BUCKET"]
    model = os.environ.get("BEDROCK_MODEL_ID", "in.anthropic.claude-haiku-5-5")
    ddb = boto3.resource("dynamodb", region_name=region)
    s3 = boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com")
    tr = boto3.client("transcribe", region_name=region)
    repo, media = Repository(table, client=ddb), MediaStore(bucket, client=s3)
    log("Setup", f"DynamoDB table {table} · S3 bucket {bucket} · region {region}")

    def pipeline(job) -> str:
        def run() -> None:
            u, j = job.user_id, job.job_id
            try:
                head = s3.head_object(Bucket=bucket, Key=job.input_s3_key)
                log("S3", f"audio in s3://{bucket[:22]}…/{job.input_s3_key.split('/')[-1]} ({head['ContentLength']//1024} KB)")
                repo.transition_job(u, j, JobStatus.TRANSCRIBING)
                log("DynamoDB", f"job {j} → TRANSCRIBING")
                tr.start_transcription_job(
                    TranscriptionJobName=j, LanguageCode=job.language_code,
                    Media={"MediaFileUri": f"s3://{bucket}/{job.input_s3_key}"},
                    OutputBucketName=bucket, OutputKey=f"users/{u}/jobs/{j}/transcript/")
                log("Transcribe", f"StartTranscriptionJob {j} · {job.language_code}")
                t0, last = time.time(), None
                while True:
                    st = tr.get_transcription_job(TranscriptionJobName=j)["TranscriptionJob"]["TranscriptionJobStatus"]
                    if st != last:
                        log("Transcribe", f"status {st} ({time.time() - t0:.0f}s)")
                        last = st
                    if st in ("COMPLETED", "FAILED"):
                        break
                    time.sleep(3)
                if st == "FAILED":
                    raise RuntimeError("Transcribe failed")
                ext = LoggedFallbackExtractor(model, region, sample)
                ev = {"user_id": u, "job_id": j, "language_code": job.language_code}
                try:
                    out = tasks.extract(ev, deps=(repo, media, ext))
                except _UseSample:
                    out = tasks.extract(ev, deps=(repo, media, ext.sample))
                rec = repo.get_recipe(u, out["recipe_id"])
                vague = sum(1 for i in rec.ingredients if i.quantity.kind.value == "vague")
                log("Validate", f"{len(rec.ingredients)} ingredients · {vague} vague amounts kept vague · "
                                f"{len(rec.clarifications)} questions for the cook")
                log("DynamoDB", f"recipe {out['recipe_id']} saved · job → {out['status']}")
            except Exception as e:  # noqa: BLE001
                log("Error", repr(e)[:150])
                repo.transition_job(u, j, JobStatus.FAILED, error_code="LIVE_PIPELINE")
        threading.Thread(target=run, daemon=True).start()
        return f"live:{job.job_id}"

    settings = Settings(app_mode="local", table_name=table, media_bucket=bucket,
                        bedrock_model_id=model, state_machine_arn=None, daily_job_quota=100)
    return Services(settings=settings, repo=repo, media=media, start_workflow=pipeline)


SERVICES: Services | None = None


class Handler(BaseHTTPRequestHandler):
    def _do(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/api/__devlog":
            since = float(dict(parse_qsl(url.query)).get("since", 0))
            with _lock:
                body = json.dumps([e for e in LOG if e["t"] > since]).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode() if length else None
        user = self.headers.get("x-local-user", "local-user")
        if not re.fullmatch(r"[a-z0-9-]{1,32}", user):
            user = "local-user"
        event = {"rawPath": url.path, "queryStringParameters": dict(parse_qsl(url.query)) or None, "body": body,
                 "requestContext": {"http": {"method": self.command},
                                    "authorizer": {"jwt": {"claims": {"sub": user}}}}}
        r = handler(event, services=SERVICES)
        if self.command != "GET" or r["statusCode"] >= 400:
            log("API", f"{self.command} {url.path} → {r['statusCode']}")
        if self.command == "POST" and url.path.endswith("/uploads/presign") and r["statusCode"] < 300:
            log("S3", "presigned PUT URL issued (browser uploads straight to S3)")
        self.send_response(r["statusCode"])
        for k, v in r["headers"].items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(r["body"].encode())

    do_GET = do_POST = do_PATCH = do_DELETE = _do

    def log_message(self, fmt: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", default=str(ROOT / "tests" / "fixtures" / "sample_extraction_gajar.json"))
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    SERVICES = setup(Path(a.sample))
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
