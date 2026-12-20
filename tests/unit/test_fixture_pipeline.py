"""Devanagari regression: run the fixture transcript + fixture extraction
through the deterministic normaliser."""
import json
from pathlib import Path

from andaaz.adapters.transcribe_output import parse_transcribe_json
from andaaz.agents.extractor import FakeExtractor
from andaaz.domain.models import ProcessingMetadata, ProvenanceSource
from andaaz.domain.normalize import build_recipe
from andaaz.domain.quantities import QuantityKind, parse_quantity

FIX = Path(__file__).parents[1] / "fixtures"


def test_devanagari_nukta_phrases_match():
    composed, decomposed = "\u095c", "\u0921\u093c"  # ड़ as one code point vs ड + nukta
    for d in (composed, decomposed):
        assert parse_quantity(f"थो{d}ा सा").kind == QuantityKind.VAGUE
        assert parse_quantity(f"1 ब{d}ा चम्मच").unit == "tbsp"
    assert parse_quantity("डेढ़ कप").value == 1.5


def test_fixture_recipe():
    t = parse_transcribe_json((FIX / "sample_transcribe_hi.json").read_bytes(), "hi-IN", "fixture")
    res = FakeExtractor(str(FIX / "sample_extraction.json")).extract(t)
    r = build_recipe(res, t, user_id="u", job_id="j",
                     metadata=ProcessingMetadata(model_id=None, prompt_version="x", source=ProvenanceSource.LOCAL_FAKE))
    kinds = {i.name_romanized: i.quantity.kind for i in r.ingredients}
    assert kinds == {
        "arhar ki dal": "exact", "paani": "exact", "haldi": "exact", "namak": "vague", "ghee": "exact",
        "jeera": "vague", "lahsun": "vague", "sookhi laal mirch": "range", "hing": "vague", "hara dhaniya": "unknown",
    }
    assert r.servings == 4
    assert all(s.evidence_ids for s in r.steps)
    # every vague/unknown/ambiguous amount produces a question; nothing is invented
    assert all(i.quantity.value is None for i in r.ingredients if i.quantity.kind in ("vague", "unknown"))
    assert len(r.open_clarifications) >= 8
    assert json.loads(r.model_dump_json())["processing"]["source"] == "LOCAL_FAKE"
