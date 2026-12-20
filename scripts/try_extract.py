"""Run the REAL Bedrock extractor once on a transcript fixture and score it
with the deterministic normaliser. Costs one Bedrock call per model.

    AWS_PROFILE=andaaz backend/.venv/Scripts/python scripts/try_extract.py in.anthropic.claude-haiku-5-5
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from andaaz.adapters.transcribe_output import parse_transcribe_json  # noqa: E402
from andaaz.agents.extractor import PROMPT_VERSION, BedrockStrandsExtractor  # noqa: E402
from andaaz.domain.models import ProcessingMetadata, ProvenanceSource  # noqa: E402
from andaaz.domain.normalize import build_recipe  # noqa: E402

model = sys.argv[1]
src = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "tests/fixtures/sample_transcribe_hi.json"
t = parse_transcribe_json(src.read_bytes(), "hi-IN", "try")
t0 = time.time()
res = BedrockStrandsExtractor(model, region="ap-south-1").extract(t)
dt = time.time() - t0
r = build_recipe(res, t, user_id="u", job_id="j", metadata=ProcessingMetadata(
    model_id=model, prompt_version=PROMPT_VERSION, source=ProvenanceSource.AWS_BEDROCK))
print(json.dumps({
    "model": model, "seconds": round(dt, 1), "title": r.title, "servings": r.servings,
    "ingredients": [(i.name_romanized or i.name_normalized, i.quantity.text, i.quantity.kind.value, i.certainty.value) for i in r.ingredients],
    "steps": len(r.steps), "steps_without_evidence": sum(1 for s in r.steps if not s.evidence_ids),
    "open_questions": len(r.open_clarifications),
    "dropped_unsupported_quantities": sum(1 for a, b in zip(res.ingredients, r.ingredients) if a.quantity_text and b.quantity.kind.value == "unknown"),
}, ensure_ascii=False, indent=1))
