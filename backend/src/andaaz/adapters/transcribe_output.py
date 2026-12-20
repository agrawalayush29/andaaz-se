"""Parse Amazon Transcribe batch JSON output into timestamped segments.

Uses `results.audio_segments` when the service provides them; otherwise
groups word items into sentences at punctuation. Segment `confidence` is the
mean of Transcribe's per-word confidences (documented as such in the UI) and
is None when the service gave none.
"""
from __future__ import annotations

import json
from statistics import mean
from typing import Any

from ..domain.models import ProvenanceSource, Transcript, TranscriptSegment


def _ms(v: str | float | None) -> int | None:
    return None if v is None else int(round(float(v) * 1000))


def _conf(items: list[dict[str, Any]]) -> float | None:
    vals = [float(i["alternatives"][0]["confidence"]) for i in items
            if i.get("type") == "pronunciation" and i["alternatives"][0].get("confidence") not in (None, "")]
    return round(mean(vals), 3) if vals else None


def parse_transcribe_json(raw: bytes | str, language_code: str, job_name: str | None) -> Transcript:
    doc = json.loads(raw)
    results = doc["results"]
    items: list[dict[str, Any]] = results.get("items", [])
    by_id = {i.get("id"): i for i in items if "id" in i}
    segments: list[TranscriptSegment] = []

    if results.get("audio_segments"):
        for n, seg in enumerate(results["audio_segments"]):
            seg_items = [by_id[i] for i in seg.get("items", []) if i in by_id]
            segments.append(TranscriptSegment(
                segment_id=f"s{n}", start_ms=_ms(seg["start_time"]) or 0,
                end_ms=_ms(seg["end_time"]) or 0, text=seg["transcript"].strip(),
                confidence=_conf(seg_items),
            ))
    else:
        buf: list[dict[str, Any]] = []

        def flush() -> None:
            words = [b for b in buf if b.get("type") == "pronunciation"]
            if not words:
                buf.clear()
                return
            text = ""
            for b in buf:
                c = b["alternatives"][0]["content"]
                text += c if b.get("type") == "punctuation" else (" " + c if text else c)
            segments.append(TranscriptSegment(
                segment_id=f"s{len(segments)}", start_ms=_ms(words[0]["start_time"]) or 0,
                end_ms=_ms(words[-1]["end_time"]) or 0, text=text, confidence=_conf(words),
            ))
            buf.clear()

        for it in items:
            buf.append(it)
            if it.get("type") == "punctuation" and it["alternatives"][0]["content"] in {".", "?", "!", "।"}:
                flush()
        flush()

    return Transcript(language_code=language_code, segments=segments,
                      source=ProvenanceSource.AWS_TRANSCRIBE, transcribe_job_name=job_name)
