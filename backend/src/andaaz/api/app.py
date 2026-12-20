"""API Gateway HTTP API (payload v2) Lambda handler.

Identity comes ONLY from the Cognito JWT claims that API Gateway's JWT
authorizer already verified (issuer, audience, expiry). Request bodies never
carry a user id.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import ValidationError

from ..adapters.repo import Conflict, NotFound, QuotaExceeded, Repository
from ..adapters.storage import AUDIO_TYPES, IMAGE_TYPES, InvalidMedia, MediaStore, audio_key, image_key
from ..config import Settings, get_settings
from ..domain.models import (
    ClarificationAnswer,
    ConsentRecord,
    CreateJobRequest,
    EvidenceType,
    Job,
    PresignRequest,
    RecipePatch,
    ScaleRequest,
)
from ..domain.recipe_ops import ClarificationNotFound, ServingsUnknown, answer_clarification, scale_recipe
from ..domain.states import InvalidTransition, JobStatus

log = logging.getLogger("andaaz.api")
log.setLevel(logging.INFO)

MAX_BODY = 256 * 1024
REQUIRED_SCOPES = {"audio_processing", "ai_extraction"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Services:
    settings: Settings
    repo: Repository
    media: MediaStore
    start_workflow: Callable[[Job], str]
    delete_transcription: Callable[[str], None] = lambda name: None


_services: Services | None = None


def default_services() -> Services:
    import boto3

    s = get_settings()
    sfn = boto3.client("stepfunctions")
    transcribe = boto3.client("transcribe")

    def start(job: Job) -> str:
        # execution name = job_id gives idempotent starts
        try:
            r = sfn.start_execution(
                stateMachineArn=s.state_machine_arn, name=job.job_id,
                input=json.dumps({"user_id": job.user_id, "job_id": job.job_id,
                                  "media_key": job.input_s3_key, "media_ext": job.media_ext,
                                  "language_code": job.language_code}),
            )
            return r["executionArn"]
        except sfn.exceptions.ExecutionAlreadyExists:
            return f"{s.state_machine_arn.replace(':stateMachine:', ':execution:')}:{job.job_id}"

    def delete_tj(name: str) -> None:
        try:
            transcribe.delete_transcription_job(TranscriptionJobName=name)
        except transcribe.exceptions.BadRequestException:
            pass

    return Services(settings=s, repo=Repository(s.table_name), media=MediaStore(s.media_bucket),
                    start_workflow=start, delete_transcription=delete_tj)


# ---------------------------------------------------------------- routing
Route = Callable[[Services, str, dict[str, str], dict[str, Any], dict[str, str]], tuple[int, Any]]
ROUTES: list[tuple[str, re.Pattern[str], Route]] = []


def route(method: str, path: str) -> Callable[[Route], Route]:
    pattern = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[A-Za-z0-9_-]{1,64})", path) + "$")

    def deco(fn: Route) -> Route:
        ROUTES.append((method, pattern, fn))
        return fn
    return deco


def _body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raise ApiError(400, "BAD_REQUEST", "binary bodies not accepted")
    if len(raw) > MAX_BODY:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", "request body too large")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ApiError(400, "BAD_JSON", "body is not valid JSON") from e
    if not isinstance(data, dict):
        raise ApiError(400, "BAD_JSON", "body must be an object")
    return data


def _user(event: dict[str, Any]) -> str:
    claims = (event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {}))
    sub = claims.get("sub")
    if not sub or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", sub):
        raise ApiError(401, "UNAUTHENTICATED", "missing identity")
    if claims.get("token_use") not in (None, "access", "id"):
        raise ApiError(401, "UNAUTHENTICATED", "unexpected token")
    return sub


def handler(event: dict[str, Any], context: Any = None, services: Services | None = None) -> dict[str, Any]:
    global _services
    svc = services or _services or default_services()
    if services is None:
        _services = svc
    request_id = event.get("requestContext", {}).get("requestId") or uuid.uuid4().hex
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "")
    try:
        user = _user(event)
        for m, pattern, fn in ROUTES:
            if m == method and (match := pattern.match(path)):
                body = _body(event) if method in ("POST", "PATCH") else {}
                status, payload = fn(svc, user, match.groupdict(), body,
                                     event.get("queryStringParameters") or {})
                return _resp(status, payload, request_id)
        raise ApiError(404, "NOT_FOUND", "route not found")
    except ApiError as e:
        return _resp(e.status, {"error": e.code, "message": e.message}, request_id)
    except ValidationError as e:
        errs = [{"loc": ".".join(map(str, x["loc"])), "msg": x["msg"]} for x in e.errors()[:10]]
        return _resp(422, {"error": "VALIDATION", "details": errs}, request_id)
    except NotFound:
        return _resp(404, {"error": "NOT_FOUND", "message": "not found"}, request_id)
    except Conflict as e:
        return _resp(409, {"error": "CONFLICT", "message": str(e)}, request_id)
    except QuotaExceeded as e:
        return _resp(429, {"error": "QUOTA", "message": str(e)}, request_id)
    except InvalidTransition:
        return _resp(409, {"error": "INVALID_STATE", "message": "job is not in a valid state"}, request_id)
    except Exception:  # noqa: BLE001 - never leak internals
        log.exception("unhandled", extra={"request_id": request_id, "path": path})
        return _resp(500, {"error": "INTERNAL", "message": "internal error"}, request_id)


def _resp(status: int, payload: Any, request_id: str) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "x-request-id": request_id,
                    "cache-control": "no-store"},
        "body": json.dumps(payload, default=str),
    }


# ----------------------------------------------------------------- routes
@route("POST", "/api/v1/uploads/presign")
def presign(svc: Services, user: str, _p: dict, body: dict, _q: dict) -> tuple[int, Any]:
    req = PresignRequest.model_validate(body)
    s = svc.settings
    if req.kind == "audio":
        if req.ext not in AUDIO_TYPES:
            raise ApiError(422, "UNSUPPORTED_TYPE", f"audio must be one of {sorted(AUDIO_TYPES)}")
        if req.size_bytes > s.max_audio_bytes:
            raise ApiError(413, "TOO_LARGE", "audio exceeds 100 MB")
        job = Job(user_id=user, media_ext=req.ext, input_s3_key="pending")
        job = job.model_copy(update={"input_s3_key": audio_key(user, job.job_id, req.ext)})
        svc.repo.create_job(job)
        up = svc.media.presign_put(job.input_s3_key, AUDIO_TYPES[req.ext], s.presign_ttl_seconds)
    else:
        if req.ext not in IMAGE_TYPES:
            raise ApiError(422, "UNSUPPORTED_TYPE", f"image must be one of {sorted(IMAGE_TYPES)}")
        if req.size_bytes > s.max_image_bytes:
            raise ApiError(413, "TOO_LARGE", "image exceeds 10 MB")
        if not req.job_id:
            raise ApiError(422, "JOB_REQUIRED", "job_id required for images")
        job = svc.repo.get_job(user, req.job_id)
        if job.status != JobStatus.UPLOAD_PENDING:
            raise ApiError(409, "INVALID_STATE", "images can only be added before processing starts")
        if len(job.image_s3_keys) >= s.max_images_per_job:
            raise ApiError(422, "TOO_MANY_IMAGES", "image limit reached")
        key = image_key(user, job.job_id, len(job.image_s3_keys), req.ext)
        svc.repo.add_job_image(job, key)
        up = svc.media.presign_put(key, IMAGE_TYPES[req.ext], s.presign_ttl_seconds)
    return 201, {"job_id": job.job_id, "upload_url": up.url, "content_type": up.content_type,
                 "expires_in": up.expires_in}


@route("POST", "/api/v1/jobs")
def create_job(svc: Services, user: str, _p: dict, body: dict, _q: dict) -> tuple[int, Any]:
    req = CreateJobRequest.model_validate(body)
    if req.consent_version != svc.settings.consent_version or not REQUIRED_SCOPES <= set(req.consent_scopes):
        raise ApiError(422, "CONSENT_REQUIRED", "consent to audio processing and AI extraction is required")
    job = svc.repo.get_job(user, req.job_id)
    if job.status != JobStatus.UPLOAD_PENDING:
        return 200, _job_view(job)  # idempotent retry
    try:
        svc.media.validate_upload(job.input_s3_key, job.media_ext, svc.settings.max_audio_bytes,
                                  AUDIO_TYPES[job.media_ext])
    except InvalidMedia as e:
        svc.repo.transition_job(user, job.job_id, JobStatus.FAILED, error_code="INVALID_MEDIA")
        raise ApiError(422, "INVALID_MEDIA", str(e)) from e
    svc.repo.record_consent(ConsentRecord(user_id=user, consent_version=req.consent_version,
                                          scopes=req.consent_scopes))
    svc.repo.consume_daily_quota(user, svc.settings.daily_job_quota)
    svc.repo.transition_job(user, job.job_id, JobStatus.UPLOADED)
    arn = svc.start_workflow(job)
    job = svc.repo.transition_job(user, job.job_id, JobStatus.QUEUED, workflow_execution_arn=arn)
    return 202, _job_view(job)


@route("GET", "/api/v1/jobs/{job_id}")
def get_job(svc: Services, user: str, p: dict, _b: dict, _q: dict) -> tuple[int, Any]:
    return 200, _job_view(svc.repo.get_job(user, p["job_id"]))


def _job_view(job: Job) -> dict[str, Any]:
    return {"job_id": job.job_id, "status": job.status, "recipe_id": job.recipe_id,
            "error_code": job.error_code, "created_at": job.created_at, "updated_at": job.updated_at}


@route("GET", "/api/v1/recipes")
def list_recipes(svc: Services, user: str, _p: dict, _b: dict, q: dict) -> tuple[int, Any]:
    try:
        limit = int(q.get("limit", 20))
    except ValueError as e:
        raise ApiError(422, "VALIDATION", "limit must be an integer") from e
    try:
        items, cursor = svc.repo.list_recipes(user, limit, q.get("cursor"))
    except ValueError as e:
        raise ApiError(400, "BAD_CURSOR", "invalid cursor") from e
    search = (q.get("q") or "").strip().lower()
    if search:
        items = [i for i in items if search in (i["title"] or "").lower()]
    return 200, {"items": items, "next_cursor": cursor}


@route("GET", "/api/v1/recipes/{recipe_id}")
def get_recipe(svc: Services, user: str, p: dict, _b: dict, _q: dict) -> tuple[int, Any]:
    r = svc.repo.get_recipe(user, p["recipe_id"])
    data = r.model_dump(mode="json")
    for ev in data["evidence"]:  # never expose raw keys; give short-lived URLs
        key = ev.pop("s3_key", None)
        if ev["type"] == EvidenceType.IMAGE and key:
            ev["url"] = svc.media.presign_get(key)
    data["audio_url"] = None
    if r.job_id:
        try:
            job = svc.repo.get_job(user, r.job_id)
            data["audio_url"] = svc.media.presign_get(job.input_s3_key)
        except NotFound:
            pass
    return 200, data


@route("GET", "/api/v1/recipes/{recipe_id}/transcript")
def get_transcript(svc: Services, user: str, p: dict, _b: dict, _q: dict) -> tuple[int, Any]:
    r = svc.repo.get_recipe(user, p["recipe_id"])
    if not r.job_id:
        raise NotFound(p["recipe_id"])
    raw = svc.media.get_json_bytes(f"users/{user}/jobs/{r.job_id}/transcript.json")
    return 200, json.loads(raw)


@route("PATCH", "/api/v1/recipes/{recipe_id}")
def patch_recipe(svc: Services, user: str, p: dict, body: dict, _q: dict) -> tuple[int, Any]:
    patch = RecipePatch.model_validate(body)
    r = svc.repo.get_recipe(user, p["recipe_id"])
    changes = patch.model_dump(exclude_unset=True, exclude={"expected_version"})
    updated = r.model_copy(update={k: getattr(patch, k) for k in changes})
    updated = type(r).model_validate(updated.model_dump())  # re-validate whole recipe
    return 200, svc.repo.update_recipe(updated, patch.expected_version).model_dump(mode="json")


@route("DELETE", "/api/v1/recipes/{recipe_id}")
def delete_recipe(svc: Services, user: str, p: dict, _b: dict, _q: dict) -> tuple[int, Any]:
    r = svc.repo.delete_recipe(user, p["recipe_id"])
    deleted_objects = 0
    if r.job_id:
        deleted_objects = svc.media.delete_prefix(f"users/{user}/jobs/{r.job_id}/")
        svc.delete_transcription(r.job_id)
        svc.repo.table.delete_item(Key={"PK": f"USER#{user}", "SK": f"JOB#{r.job_id}"})
    return 200, {"deleted": True, "recipe_id": r.recipe_id, "media_objects_deleted": deleted_objects}


@route("POST", "/api/v1/recipes/{recipe_id}/clarifications")
def clarify(svc: Services, user: str, p: dict, body: dict, _q: dict) -> tuple[int, Any]:
    ans = ClarificationAnswer.model_validate(body)
    r = svc.repo.get_recipe(user, p["recipe_id"])
    try:
        updated = answer_clarification(r, ans)
    except ClarificationNotFound as e:
        raise ApiError(404, "NOT_FOUND", "clarification not found") from e
    saved = svc.repo.update_recipe(updated, ans.expected_version)
    if r.job_id and not saved.open_clarifications:
        try:
            job = svc.repo.get_job(user, r.job_id)
            if job.status == JobStatus.NEEDS_CLARIFICATION:
                svc.repo.transition_job(user, r.job_id, JobStatus.COMPLETED)
        except NotFound:
            pass
    return 200, saved.model_dump(mode="json")


@route("POST", "/api/v1/recipes/{recipe_id}/scale")
def scale(svc: Services, user: str, p: dict, body: dict, _q: dict) -> tuple[int, Any]:
    req = ScaleRequest.model_validate(body)
    r = svc.repo.get_recipe(user, p["recipe_id"])
    try:
        return 200, scale_recipe(r, req.target_servings).model_dump(mode="json")
    except ServingsUnknown as e:
        raise ApiError(422, "SERVINGS_UNKNOWN", str(e)) from e
