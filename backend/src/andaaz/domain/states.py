"""Job lifecycle. The transition table is the single source of truth; the
DynamoDB repository enforces it with conditional writes."""
from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    UPLOAD_PENDING = "UPLOAD_PENDING"
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    TRANSCRIBING = "TRANSCRIBING"
    EXTRACTING = "EXTRACTING"
    VALIDATING = "VALIDATING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
)

_FORWARD: dict[JobStatus, set[JobStatus]] = {
    JobStatus.UPLOAD_PENDING: {JobStatus.UPLOADED},
    JobStatus.UPLOADED: {JobStatus.QUEUED},
    JobStatus.QUEUED: {JobStatus.TRANSCRIBING},
    JobStatus.TRANSCRIBING: {JobStatus.EXTRACTING},
    JobStatus.EXTRACTING: {JobStatus.VALIDATING},
    JobStatus.VALIDATING: {JobStatus.NEEDS_CLARIFICATION, JobStatus.COMPLETED},
    JobStatus.NEEDS_CLARIFICATION: {JobStatus.COMPLETED},
}

TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    s: frozenset(
        _FORWARD.get(s, set())
        | ({JobStatus.FAILED, JobStatus.CANCELLED} if s not in TERMINAL else set())
    )
    for s in JobStatus
}


class InvalidTransition(ValueError):
    pass


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    return target in TRANSITIONS[current]


def assert_transition(current: JobStatus, target: JobStatus) -> None:
    if not can_transition(current, target):
        raise InvalidTransition(f"{current} -> {target} is not allowed")


def predecessors(target: JobStatus) -> list[JobStatus]:
    """States from which `target` is reachable in one step (used to build
    DynamoDB condition expressions)."""
    return [s for s, nxt in TRANSITIONS.items() if target in nxt]
