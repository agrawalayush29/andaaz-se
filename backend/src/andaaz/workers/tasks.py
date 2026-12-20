"""Step Functions task handlers.

The state machine (infrastructure/cdk/lib/workflow-stack.ts) calls Amazon
Transcribe directly via SDK integrations; these Lambdas handle job-state
writes, transcript parsing, Bedrock extraction and failure recording.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from pydantic import ValidationError

from ..adapters.repo import Repository
from ..adapters.storage import MediaStore
from ..adapters.transcribe_output import parse_transcribe_json
from ..agents.extractor import PROMPT_VERSION, BedrockStrandsExtractor, FakeExtractor, RecipeExtractor
from ..config import get_settings
from ..domain.models import ProcessingMetadata, ProvenanceSource
from ..domain.normalize import NotARecipe, build_recipe
from ..domain.states import TERMINAL, JobStatus

log = logging.getLogger("andaaz.worker")
log.setLevel(logging.INFO)


class ModelOutputInvalid(Exception):
    """Raised (and retried by Step Functions a bounded number of times) when
    the model output fails schema validation."""


def _deps() -> tuple[Repository, MediaStore, RecipeExtractor]:
    s = get_settings()
    extractor: RecipeExtractor = (
        FakeExtractor() if s.app_mode == "local"
        else BedrockStrandsExtractor(s.bedrock_model_id or "", region=os.environ.get("BEDROCK_REGION"))
    )
    return Repository(s.table_name), MediaStore(s.media_bucket), extractor


def set_status(event: dict[str, Any], _ctx: Any = None) -> dict[str, Any]:
    repo, _, _ = _deps()
    repo.transition_job(event["user_id"], event["job_id"], JobStatus(event["status"]),
                        **({"transcribe_job_name": event["job_id"]} if event["status"] == "TRANSCRIBING" else {}))
    return event


def extract(event: dict[str, Any], _ctx: Any = None, deps: tuple | None = None) -> dict[str, Any]:
    repo, media, extractor = deps or _deps()
    user_id, job_id = event["user_id"], event["job_id"]
    lang = event.get("language_code", "hi-IN")

    raw = media.get_json_bytes(f"users/{user_id}/jobs/{job_id}/transcript/{job_id}.json")
    transcript = parse_transcribe_json(raw, lang, job_id)
    media.put_json(f"users/{user_id}/jobs/{job_id}/transcript.json", transcript.model_dump_json())
    if not transcript.segments:
        raise NotARecipe("empty transcript")

    repo.transition_job(user_id, job_id, JobStatus.EXTRACTING)
    try:
        result = extractor.extract(transcript)
    except ValidationError as e:
        log.warning("model output invalid", extra={"job_id": job_id, "errors": len(e.errors())})
        raise ModelOutputInvalid("model output failed schema validation") from e

    repo.transition_job(user_id, job_id, JobStatus.VALIDATING)
    source = ProvenanceSource.LOCAL_FAKE if isinstance(extractor, FakeExtractor) else ProvenanceSource.AWS_BEDROCK
    recipe = build_recipe(
        result, transcript, user_id=user_id, job_id=job_id,
        metadata=ProcessingMetadata(model_id=extractor.model_id, prompt_version=PROMPT_VERSION,
                                    transcribe_job_name=job_id, source=source),
    )
    repo.put_new_recipe(recipe)
    final = JobStatus.NEEDS_CLARIFICATION if recipe.open_clarifications else JobStatus.COMPLETED
    repo.transition_job(user_id, job_id, final, recipe_id=recipe.recipe_id)
    # log ids and counts only — never transcript text
    log.info("extracted", extra={"job_id": job_id, "ingredients": len(recipe.ingredients),
                                 "steps": len(recipe.steps), "clarifications": len(recipe.clarifications)})
    return {"user_id": user_id, "job_id": job_id, "recipe_id": recipe.recipe_id, "status": final.value}


ERROR_CODES = {
    "NotARecipe": "NOT_A_RECIPE",
    "ModelOutputInvalid": "MODEL_OUTPUT_INVALID",
    "TranscribeFailed": "TRANSCRIBE_FAILED",
    "TranscribeTimeout": "TRANSCRIBE_TIMEOUT",
    "States.Timeout": "TIMEOUT",
}


def mark_failed(event: dict[str, Any], _ctx: Any = None) -> dict[str, Any]:
    repo, _, _ = _deps()
    err = (event.get("error") or {}).get("Error", "Unknown")
    code = ERROR_CODES.get(err.rsplit(".", 1)[-1] if "." in err and not err.startswith("States.") else err,
                           "PROCESSING_FAILED")
    job = repo.get_job(event["user_id"], event["job_id"])
    if job.status in TERMINAL:  # e.g. failure after the recipe was saved: keep the real outcome
        log.warning("failure after terminal state", extra={"job_id": job.job_id, "error": err})
        return {"job_id": job.job_id, "status": job.status.value, "error_code": code}
    repo.transition_job(event["user_id"], event["job_id"], JobStatus.FAILED, error_code=code)
    return {"job_id": event["job_id"], "status": "FAILED", "error_code": code}
