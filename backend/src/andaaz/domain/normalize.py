"""Deterministic post-processing of model output.

Everything here is pure Python: it validates evidence references against the
real transcript, parses quantities, assigns certainty, and creates
clarification questions. The model never decides an exact amount.
"""
from __future__ import annotations

import re
import unicodedata

from .models import (
    Certainty,
    Clarification,
    Evidence,
    EvidenceType,
    ExtractionResult,
    Ingredient,
    ProcessingMetadata,
    Recipe,
    Step,
    Transcript,
    new_id,
)
from .quantities import QuantityKind, find_vague_phrase, parse_quantity


class NotARecipe(ValueError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s).lower()).strip()


def _evidence_for(
    segment_ids: list[str], transcript: Transcript, evidence: dict[tuple[str, ...], Evidence]
) -> list[str]:
    """Keep only segment ids that really exist; one Evidence per id-set."""
    segs = transcript.by_id()
    valid = tuple(sorted({s for s in segment_ids if s in segs}, key=lambda s: segs[s].start_ms))
    if not valid:
        return []
    if valid not in evidence:
        evidence[valid] = Evidence(
            evidence_id=new_id("evd"),
            type=EvidenceType.TRANSCRIPT,
            segment_ids=list(valid),
            start_ms=min(segs[s].start_ms for s in valid),
            end_ms=max(segs[s].end_ms for s in valid),
            source=transcript.source,
        )
    return [evidence[valid].evidence_id]


def _phrase_in_segments(phrase: str, segment_ids: list[str], transcript: Transcript) -> bool:
    segs = transcript.by_id()
    text = _norm(" ".join(segs[s].text for s in segment_ids if s in segs))
    return _norm(phrase) in text


def build_recipe(
    result: ExtractionResult,
    transcript: Transcript,
    *,
    user_id: str,
    job_id: str,
    metadata: ProcessingMetadata,
) -> Recipe:
    if result.not_a_recipe or not (result.ingredients or result.steps):
        raise NotARecipe("No recipe found in the recording")

    evidence: dict[tuple[str, ...], Evidence] = {}
    clarifications: list[Clarification] = []
    ingredients: list[Ingredient] = []

    for ex in result.ingredients:
        ev_ids = _evidence_for(ex.segment_ids, transcript, evidence)
        q = parse_quantity(ex.quantity_text)

        # Guardrail: a quantity the model claims was said must appear in the
        # cited transcript text, otherwise it is treated as not said.
        if q.kind in (QuantityKind.EXACT, QuantityKind.RANGE) and not (
            ev_ids and _phrase_in_segments(q.text, ex.segment_ids, transcript)
        ):
            q = parse_quantity(None)

        if not ev_ids:
            certainty = Certainty.UNKNOWN
        elif q.kind in (QuantityKind.EXACT, QuantityKind.RANGE):
            certainty = Certainty.EXPLICIT
        else:
            certainty = Certainty.INFERRED

        needs = q.kind in (QuantityKind.VAGUE, QuantityKind.UNKNOWN) or q.unit_ambiguous
        ing = Ingredient(
            name_original=ex.name_original,
            name_romanized=ex.name_romanized,
            name_normalized=ex.name_normalized,
            quantity=q,
            certainty=certainty,
            evidence_ids=ev_ids,
            requires_confirmation=needs,
        )
        ingredients.append(ing)
        if needs:
            clarifications.append(_ingredient_question(ing))

    steps: list[Step] = []
    for i, ex in enumerate(result.steps, start=1):
        ev_ids = _evidence_for(ex.segment_ids, transcript, evidence)
        vague_time = ex.duration_text and find_vague_phrase(ex.duration_text)
        step = Step(
            sequence=i,
            instruction_original=ex.instruction_original,
            instruction_romanized=ex.instruction_romanized,
            instruction_normalized=ex.instruction_normalized,
            cues=ex.cues,
            duration_text=ex.duration_text,
            evidence_ids=ev_ids,
            certainty=Certainty.EXPLICIT if ev_ids else Certainty.UNKNOWN,
            requires_confirmation=not ev_ids,
        )
        steps.append(step)
        if not ev_ids:
            clarifications.append(Clarification(
                field_path=f"steps[{step.step_id}]",
                question=f"Step {i} could not be linked to the recording. Is it correct?",
                proposed_interpretation=step.instruction_normalized,
                previous_value=step.instruction_original,
            ))
        elif vague_time:
            clarifications.append(Clarification(
                field_path=f"steps[{step.step_id}].duration_text",
                question=f"Step {i} says '{ex.duration_text}'. Roughly how long, or what cue tells you it's done?",
                previous_value=ex.duration_text,
            ))

    servings_q = parse_quantity(result.servings_text)
    servings = (
        int(servings_q.value)
        if servings_q.kind == QuantityKind.EXACT and servings_q.value and servings_q.value == int(servings_q.value)
        else None
    )

    return Recipe(
        user_id=user_id,
        job_id=job_id,
        title=result.title,
        description=result.description,
        source_language=transcript.language_code,
        servings=servings,
        servings_certainty=Certainty.EXPLICIT if servings else Certainty.UNKNOWN,
        total_time_text=result.total_time_text,
        equipment=result.equipment,
        ingredients=ingredients,
        steps=steps,
        evidence=list(evidence.values()),
        clarifications=clarifications,
        processing=metadata,
    )


def _ingredient_question(ing: Ingredient) -> Clarification:
    q = ing.quantity
    name = ing.name_romanized or ing.name_normalized
    if q.kind == QuantityKind.VAGUE:
        question = f"'{q.text}' {name} — how much do you usually use? (e.g. '1 tsp', or keep it 'to taste')"
    elif q.unit == "spoon":
        question = f"'{q.text}' {name} — teaspoon or tablespoon? (e.g. '2 tsp')"
    elif q.unit_ambiguous:
        question = f"'{q.text}' {name} — how big is your {q.unit}? (e.g. '1 cup', '200 ml'), or keep it as is"
    else:
        question = f"How much {name} goes in? It wasn't mentioned in the recording."
    return Clarification(
        field_path=f"ingredients[{ing.ingredient_id}].quantity",
        question=question,
        previous_value=q.text or None,
    )
