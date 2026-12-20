"""Domain models and API/model-output contracts (Pydantic v2, strict)."""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .quantities import Quantity
from .states import JobStatus

SCHEMA_VERSION = "1.0"


def now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:20]}"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Certainty(StrEnum):
    EXPLICIT = "explicit"            # said/shown clearly
    INFERRED = "inferred"            # model inferred from context
    VISUAL = "visual"                # from a user image
    ESTIMATED = "estimated"          # model estimate, labelled as such
    USER_CONFIRMED = "user_confirmed"
    UNKNOWN = "unknown"


class EvidenceType(StrEnum):
    TRANSCRIPT = "transcript"
    IMAGE = "image"
    USER = "user"


class ProvenanceSource(StrEnum):
    AWS_TRANSCRIBE = "aws_transcribe"
    AWS_BEDROCK = "aws_bedrock"
    USER = "user"
    LOCAL_FAKE = "LOCAL_FAKE"        # local dev only, always shown in UI


class TranscriptSegment(Strict):
    segment_id: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    confidence: float | None = Field(default=None, ge=0, le=1)  # only if service gave one
    speaker: str | None = None

    @model_validator(mode="after")
    def _order(self) -> TranscriptSegment:
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms < start_ms")
        return self


class Transcript(Strict):
    language_code: str
    segments: list[TranscriptSegment]
    source: ProvenanceSource
    transcribe_job_name: str | None = None

    def by_id(self) -> dict[str, TranscriptSegment]:
        return {s.segment_id: s for s in self.segments}


class Evidence(Strict):
    evidence_id: str
    type: EvidenceType
    segment_ids: list[str] = []
    s3_key: str | None = None        # images only; never returned to clients raw
    start_ms: int | None = None
    end_ms: int | None = None
    source: ProvenanceSource
    created_at: datetime = Field(default_factory=now)


class Ingredient(Strict):
    ingredient_id: str = Field(default_factory=lambda: new_id("ing"))
    name_original: str
    name_romanized: str | None = None
    name_normalized: str
    quantity: Quantity
    certainty: Certainty
    evidence_ids: list[str] = []
    requires_confirmation: bool = False


class Step(Strict):
    step_id: str = Field(default_factory=lambda: new_id("stp"))
    sequence: int = Field(ge=1)
    instruction_original: str
    instruction_romanized: str | None = None
    instruction_normalized: str
    cues: list[str] = []             # "jab tak tel chhod de" -> sensory cue
    duration_text: str | None = None
    evidence_ids: list[str] = []
    certainty: Certainty
    requires_confirmation: bool = False


class Clarification(Strict):
    clarification_id: str = Field(default_factory=lambda: new_id("clr"))
    field_path: str                  # e.g. "ingredients[ing_x].quantity"
    question: str
    proposed_interpretation: str | None = None
    user_answer: str | None = None
    confirmed_at: datetime | None = None
    previous_value: str | None = None
    updated_value: str | None = None


class ProcessingMetadata(Strict):
    model_id: str | None
    prompt_version: str
    schema_version: str = SCHEMA_VERSION
    transcribe_job_name: str | None = None
    source: ProvenanceSource
    processed_at: datetime = Field(default_factory=now)


class Recipe(Strict):
    recipe_id: str = Field(default_factory=lambda: new_id("rcp"))
    user_id: str
    job_id: str | None = None
    title: str
    description: str | None = None
    source_language: str
    servings: int | None = Field(default=None, ge=1, le=200)
    servings_certainty: Certainty = Certainty.UNKNOWN
    total_time_text: str | None = None
    equipment: list[str] = []
    ingredients: list[Ingredient]
    steps: list[Step]
    evidence: list[Evidence] = []
    clarifications: list[Clarification] = []
    processing: ProcessingMetadata | None = None
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    version: int = 1

    @property
    def open_clarifications(self) -> list[Clarification]:
        return [c for c in self.clarifications if c.confirmed_at is None]


class Job(Strict):
    job_id: str = Field(default_factory=lambda: new_id("job"))
    user_id: str
    recipe_id: str | None = None
    status: JobStatus = JobStatus.UPLOAD_PENDING
    language_code: str = "hi-IN"
    media_ext: str
    input_s3_key: str
    image_s3_keys: list[str] = []
    transcribe_job_name: str | None = None
    workflow_execution_arn: str | None = None
    error_code: str | None = None
    retry_count: int = 0
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class ConsentRecord(Strict):
    user_id: str
    consent_version: str
    accepted_at: datetime = Field(default_factory=now)
    scopes: list[Literal["audio_processing", "image_processing", "ai_extraction"]]


# ---------------------------------------------------------------- API inputs

AudioExt = Literal["webm", "m4a", "mp3", "wav", "ogg"]
ImageExt = Literal["jpg", "png", "webp"]
LanguageCode = Literal["hi-IN", "en-IN"]


class PresignRequest(Strict):
    kind: Literal["audio", "image"]
    ext: str
    size_bytes: Annotated[int, Field(gt=0)]
    job_id: str | None = None        # required for image; audio creates the job


class CreateJobRequest(Strict):
    job_id: str
    consent_version: str
    consent_scopes: list[Literal["audio_processing", "image_processing", "ai_extraction"]]


class RecipePatch(Strict):
    expected_version: int
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    servings: int | None = Field(default=None, ge=1, le=200)
    ingredients: list[Ingredient] | None = None
    steps: list[Step] | None = None


class ClarificationAnswer(Strict):
    clarification_id: str
    answer: str = Field(min_length=1, max_length=500)
    expected_version: int


class ScaleRequest(Strict):
    target_servings: int = Field(ge=1, le=200)


# ------------------------------------------------------ model output contract
# What the LLM must return. Kept deliberately small; everything deterministic
# (quantity parsing, certainty downgrades, clarifications) happens in code.


class ExtractedIngredient(Strict):
    name_original: str = Field(max_length=200)
    name_romanized: str | None = Field(default=None, max_length=200)
    name_normalized: str = Field(max_length=200, description="English name")
    quantity_text: str | None = Field(
        default=None, max_length=120,
        description="Quantity EXACTLY as spoken, e.g. 'thoda sa', '2 chammach'. Null if not said.",
    )
    segment_ids: list[str] = Field(description="Transcript segment ids supporting this")


class ExtractedStep(Strict):
    instruction_original: str = Field(max_length=1000)
    instruction_romanized: str | None = Field(default=None, max_length=1000)
    instruction_normalized: str = Field(max_length=1000, description="Clear English")
    cues: list[str] = Field(default=[], description="Sensory/doneness cues as spoken")
    duration_text: str | None = Field(default=None, max_length=120)
    segment_ids: list[str]


class ExtractionResult(Strict):
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    servings_text: str | None = None
    total_time_text: str | None = None
    equipment: list[str] = []
    ingredients: list[ExtractedIngredient]
    steps: list[ExtractedStep]
    not_a_recipe: bool = Field(
        default=False, description="True if the transcript contains no recipe"
    )
