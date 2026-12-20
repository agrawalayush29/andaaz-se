"""Environment configuration. No secrets live here: Lambda execution roles
provide AWS credentials; everything else is non-secret config."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    app_mode: str                 # "aws" | "local"
    table_name: str
    media_bucket: str
    bedrock_model_id: str | None  # model id or inference-profile id, set at deploy
    state_machine_arn: str | None
    presign_ttl_seconds: int = 300
    max_audio_bytes: int = 100 * 1024 * 1024
    max_image_bytes: int = 10 * 1024 * 1024
    max_images_per_job: int = 6
    daily_job_quota: int = 10
    consent_version: str = "2026-12-v1"


@lru_cache
def get_settings() -> Settings:
    s = Settings(
        app_mode=os.environ.get("APP_MODE", "aws"),
        table_name=os.environ.get("TABLE_NAME", "andaaz"),
        media_bucket=os.environ.get("MEDIA_BUCKET", "andaaz-media-local"),
        bedrock_model_id=os.environ.get("BEDROCK_MODEL_ID") or None,
        state_machine_arn=os.environ.get("STATE_MACHINE_ARN") or None,
    )
    if s.app_mode not in ("aws", "local"):
        raise RuntimeError("APP_MODE must be 'aws' or 'local'")
    # Fakes must never run inside AWS Lambda.
    if s.app_mode == "local" and os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        raise RuntimeError("APP_MODE=local is not allowed in Lambda")
    return s
