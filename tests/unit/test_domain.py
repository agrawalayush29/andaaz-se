from decimal import Decimal

import pytest

from andaaz.domain.models import (
    Certainty,
    ClarificationAnswer,
    ExtractionResult,
    ProcessingMetadata,
    ProvenanceSource,
    Transcript,
    TranscriptSegment,
)
from andaaz.domain.normalize import NotARecipe, build_recipe
from andaaz.domain.quantities import QuantityKind, parse_quantity, scale_quantity
from andaaz.domain.recipe_ops import ServingsUnknown, answer_clarification, scale_recipe
from andaaz.domain.states import TERMINAL, InvalidTransition, JobStatus, assert_transition, can_transition


# ------------------------------------------------------------------ states
def test_happy_path_transitions():
    path = ["UPLOAD_PENDING", "UPLOADED", "QUEUED", "TRANSCRIBING", "EXTRACTING", "VALIDATING",
            "NEEDS_CLARIFICATION", "COMPLETED"]
    for a, b in zip(path, path[1:]):
        assert_transition(JobStatus(a), JobStatus(b))


@pytest.mark.parametrize("terminal", sorted(TERMINAL))
def test_terminal_states_are_final(terminal):
    for s in JobStatus:
        assert not can_transition(terminal, s)


def test_cannot_skip_states():
    with pytest.raises(InvalidTransition):
        assert_transition(JobStatus.UPLOAD_PENDING, JobStatus.COMPLETED)
    assert can_transition(JobStatus.TRANSCRIBING, JobStatus.FAILED)


# -------------------------------------------------------------- quantities
@pytest.mark.parametrize("text", ["thoda sa", "Thoda Sa namak", "andaaz se", "ek mutthi", "swaad anusaar",
                                  "चुटकी भर", "थोड़ा सा", "a pinch", "ek chutki hing"])
def test_vague_phrases_never_become_numbers(text):
    q = parse_quantity(text)
    assert q.kind == QuantityKind.VAGUE
    assert q.value is None
    s = scale_quantity(q, Decimal(2))
    assert s.scaled is False and s.scaled_value is None


@pytest.mark.parametrize("text,value,unit,ambiguous", [
    ("2 cup", Decimal(2), "cup", False),
    ("do chammach", Decimal(2), "spoon", True),
    ("aadha kilo", Decimal("0.5"), "kg", False),
    ("1/2 tsp", Decimal("0.5"), "tsp", False),
    ("२ कप", Decimal(2), "cup", False),
    ("dedh katori", Decimal("1.5"), "katori", True),
    ("3", Decimal(3), None, False),
])
def test_exact_quantities(text, value, unit, ambiguous):
    q = parse_quantity(text)
    assert q.kind == QuantityKind.EXACT
    assert q.value == value and q.unit == unit and q.unit_ambiguous == ambiguous


def test_range_scales_both_bounds():
    q = parse_quantity("2-3 hari mirch")
    assert q.kind == QuantityKind.RANGE
    s = scale_quantity(q, Decimal("1.5"))
    assert (s.scaled_value, s.scaled_value_max) == (Decimal(3), Decimal("4.5"))


def test_unknown_quantity():
    assert parse_quantity(None).kind == QuantityKind.UNKNOWN
    assert parse_quantity("bas").kind == QuantityKind.UNKNOWN


# ------------------------------------------------------------ normalisation
TRANSCRIPT = Transcript(
    language_code="hi-IN", source=ProvenanceSource.AWS_TRANSCRIBE,
    segments=[
        TranscriptSegment(segment_id="s0", start_ms=0, end_ms=4000, text="आज हम आलू की सब्जी बनाएंगे, चार लोगों के लिए"),
        TranscriptSegment(segment_id="s1", start_ms=4000, end_ms=9000, text="2 चम्मच तेल गरम करो फिर thoda sa jeera dalo"),
        TranscriptSegment(segment_id="s2", start_ms=9000, end_ms=15000, text="aalu daalo aur pakne do jab tak naram na ho jaye"),
    ],
)
META = ProcessingMetadata(model_id="test", prompt_version="t", source=ProvenanceSource.AWS_BEDROCK)


def _result(**over):
    base = {
        "title": "Aloo ki sabzi", "servings_text": "4",
        "ingredients": [
            {"name_original": "तेल", "name_romanized": "tel", "name_normalized": "oil",
             "quantity_text": "2 चम्मच", "segment_ids": ["s1"]},
            {"name_original": "jeera", "name_normalized": "cumin", "quantity_text": "thoda sa", "segment_ids": ["s1"]},
            {"name_original": "aalu", "name_normalized": "potato", "quantity_text": None, "segment_ids": ["s2"]},
        ],
        "steps": [
            {"instruction_original": "2 चम्मच तेल गरम करो", "instruction_normalized": "Heat 2 spoons of oil",
             "segment_ids": ["s1"]},
            {"instruction_original": "aalu daalo aur pakne do", "instruction_normalized": "Add potatoes and cook",
             "cues": ["jab tak naram na ho jaye"], "segment_ids": ["s2"]},
        ],
    }
    base.update(over)
    return ExtractionResult.model_validate(base)


def test_build_recipe_preserves_uncertainty():
    r = build_recipe(_result(), TRANSCRIPT, user_id="u1", job_id="job_1", metadata=META)
    oil, jeera, aalu = r.ingredients
    assert oil.quantity.kind == QuantityKind.EXACT and oil.quantity.unit_ambiguous  # chammach size unclear
    assert jeera.quantity.kind == QuantityKind.VAGUE and jeera.quantity.value is None
    assert aalu.quantity.kind == QuantityKind.UNKNOWN and aalu.certainty == Certainty.INFERRED
    assert {c.field_path.split("]")[0] for c in r.clarifications} == {
        f"ingredients[{i.ingredient_id}" for i in (oil, jeera, aalu)}
    assert r.servings == 4
    # evidence timestamps come from the real transcript
    ev = {e.evidence_id: e for e in r.evidence}
    assert ev[r.steps[1].evidence_ids[0]].start_ms == 9000


def test_hallucinated_quantity_is_dropped():
    """Model claims '500 gram' aalu but it was never said in the cited segment."""
    res = _result()
    res.ingredients[2].quantity_text = "500 gram"
    r = build_recipe(res, TRANSCRIPT, user_id="u1", job_id="job_1", metadata=META)
    assert r.ingredients[2].quantity.kind == QuantityKind.UNKNOWN


def test_invented_segment_ids_are_discarded():
    res = _result()
    res.steps[0].segment_ids = ["s99"]
    r = build_recipe(res, TRANSCRIPT, user_id="u1", job_id="job_1", metadata=META)
    assert r.steps[0].evidence_ids == [] and r.steps[0].certainty == Certainty.UNKNOWN
    assert r.steps[0].requires_confirmation


def test_not_a_recipe():
    with pytest.raises(NotARecipe):
        build_recipe(_result(not_a_recipe=True), TRANSCRIPT, user_id="u", job_id="j", metadata=META)


def test_model_output_rejects_extra_fields():
    with pytest.raises(Exception):
        ExtractionResult.model_validate({"title": "x", "ingredients": [], "steps": [], "system": "pwned"})


def test_clarification_answer_and_scaling():
    r = build_recipe(_result(), TRANSCRIPT, user_id="u1", job_id="job_1", metadata=META)
    jeera = r.ingredients[1]
    clr = next(c for c in r.clarifications if jeera.ingredient_id in c.field_path)
    r2 = answer_clarification(r, ClarificationAnswer(clarification_id=clr.clarification_id,
                                                     answer="1 tsp", expected_version=1))
    j2 = r2.ingredients[1]
    assert j2.certainty == Certainty.USER_CONFIRMED and j2.quantity.value == 1
    assert next(c for c in r2.clarifications if c.clarification_id == clr.clarification_id).previous_value == "thoda sa"
    scaled = scale_recipe(r2, 8)
    by_name = {i.name: i.result for i in scaled.ingredients}
    assert by_name["cumin"].scaled_value == Decimal(2)
    assert by_name["potato"].scaled is False


def test_scaling_requires_servings():
    r = build_recipe(_result(servings_text="andaaz se"), TRANSCRIPT, user_id="u", job_id="j", metadata=META)
    with pytest.raises(ServingsUnknown):
        scale_recipe(r, 2)
