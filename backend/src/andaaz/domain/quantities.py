"""Deterministic quantity parsing and scaling.

Core rule of the product: an imprecise phrase ("thoda sa", "andaaz se",
"ek mutthi") is NEVER converted into an exact amount. Only explicit numeric
quantities with a known unit are scaled arithmetically.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class QuantityKind(StrEnum):
    EXACT = "exact"        # "2 cup", "do chammach"
    RANGE = "range"        # "2-3 hari mirch"
    VAGUE = "vague"        # "thoda sa", "ek mutthi", "swaad anusaar"
    UNKNOWN = "unknown"    # nothing said


class Quantity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str                       # exactly what was said / written
    kind: QuantityKind
    value: Decimal | None = None    # lower bound for RANGE
    value_max: Decimal | None = None
    unit: str | None = None         # canonical unit key, see UNITS
    unit_ambiguous: bool = False    # e.g. "chammach" could be tsp or tbsp
    vague_reason: str | None = None


# canonical unit -> aliases (Roman + Devanagari)
UNITS: dict[str, tuple[str, ...]] = {
    "g": ("g", "gm", "gms", "gram", "grams", "ग्राम"),
    "kg": ("kg", "kilo", "kilogram", "किलो"),
    "ml": ("ml", "millilitre", "milliliter"),
    "l": ("l", "litre", "liter", "लीटर"),
    "tsp": ("tsp", "teaspoon", "chhota chammach", "chota chammach", "छोटा चम्मच"),
    "tbsp": ("tbsp", "tablespoon", "bada chammach", "बड़ा चम्मच"),
    "spoon": ("spoon", "chammach", "chamach", "चम्मच"),
    "cup": ("cup", "cups", "कप"),
    "katori": ("katori", "katoris", "कटोरी"),
    "glass": ("glass", "gilas", "गिलास"),
    "piece": ("piece", "pieces", "pc", "nag", "दाना", "dana"),
    "clove": ("clove", "cloves", "kali", "कली"),
    "inch": ("inch", "inches", "इंच"),
}
AMBIGUOUS_UNITS = {"spoon", "katori", "glass"}


# Vague phrases (Roman + Devanagari). Matching any of these forces VAGUE,
# even if a number word also appears ("ek mutthi" contains "ek").
VAGUE_PHRASES: dict[str, str] = {
    "andaaz se": "cook's own estimate",
    "andaz se": "cook's own estimate",
    "अंदाज़ से": "cook's own estimate",
    "अंदाज से": "cook's own estimate",
    "thoda sa": "small unspecified amount",
    "thoda": "small unspecified amount",
    "थोड़ा": "small unspecified amount",
    "thodi si": "small unspecified amount",
    "थोड़ी": "small unspecified amount",
    "zyada": "large unspecified amount",
    "ज़्यादा": "large unspecified amount",
    "mutthi": "a handful (hand-size dependent)",
    "muthi": "a handful (hand-size dependent)",
    "मुट्ठी": "a handful (hand-size dependent)",
    "chutki": "a pinch (finger-size dependent)",
    "चुटकी": "a pinch (finger-size dependent)",
    "pinch": "a pinch (finger-size dependent)",
    "handful": "a handful (hand-size dependent)",
    "swaad anusaar": "to taste",
    "swad anusar": "to taste",
    "स्वाद अनुसार": "to taste",
    "to taste": "to taste",
    "as needed": "as needed",
    "zarurat anusaar": "as needed",
    "जरूरत अनुसार": "as needed",
    "aankh se": "by eye",
}

NUMBER_WORDS: dict[str, Decimal] = {
    "aadha": Decimal("0.5"), "adha": Decimal("0.5"), "आधा": Decimal("0.5"),
    "half": Decimal("0.5"),
    "paav": Decimal("0.25"), "पाव": Decimal("0.25"),
    "sawa": Decimal("1.25"), "सवा": Decimal("1.25"),
    "dedh": Decimal("1.5"), "डेढ़": Decimal("1.5"),
    "dhai": Decimal("2.5"), "dhaai": Decimal("2.5"), "ढाई": Decimal("2.5"),
    "ek": Decimal(1), "एक": Decimal(1), "one": Decimal(1),
    "do": Decimal(2), "दो": Decimal(2), "two": Decimal(2),
    "teen": Decimal(3), "तीन": Decimal(3), "three": Decimal(3),
    "char": Decimal(4), "chaar": Decimal(4), "चार": Decimal(4), "four": Decimal(4),
    "paanch": Decimal(5), "panch": Decimal(5), "पांच": Decimal(5), "five": Decimal(5),
    "chhe": Decimal(6), "chhah": Decimal(6), "छह": Decimal(6), "six": Decimal(6),
    "saat": Decimal(7), "सात": Decimal(7), "seven": Decimal(7),
    "aath": Decimal(8), "आठ": Decimal(8), "eight": Decimal(8),
    "nau": Decimal(9), "नौ": Decimal(9), "nine": Decimal(9),
    "das": Decimal(10), "दस": Decimal(10), "ten": Decimal(10),
}

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


# Normalise lexicon keys the same way as input text (e.g. "ड़" U+095C
# decomposes under NFC), so Devanagari matching is reliable.
VAGUE_PHRASES = {_nfc(k): v for k, v in VAGUE_PHRASES.items()}
NUMBER_WORDS = {_nfc(k): v for k, v in NUMBER_WORDS.items()}
_ALIAS_TO_UNIT = sorted(
    ((_nfc(alias), unit) for unit, aliases in UNITS.items() for alias in aliases),
    key=lambda p: -len(p[0]),
)
_NUM = r"\d+(?:\.\d+)?(?:/\d+)?"
_RANGE_RE = re.compile(rf"^\s*({_NUM})\s*(?:-|–|to|se)\s*({_NUM})\b\s*(.*)$")
_NUM_RE = re.compile(rf"^\s*({_NUM})\s*(.*)$")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_DEVANAGARI_DIGITS)
    return re.sub(r"\s+", " ", text.strip().lower())


def _to_decimal(tok: str) -> Decimal:
    if "/" in tok:
        n, d = tok.split("/")
        return Decimal(n) / Decimal(d)
    return Decimal(tok)


def _match_unit(rest: str) -> tuple[str | None, str]:
    rest = rest.strip()
    for alias, unit in _ALIAS_TO_UNIT:
        if rest == alias or rest.startswith(alias + " "):
            return unit, rest[len(alias):].strip()
    return None, rest


def find_vague_phrase(text: str) -> tuple[str, str] | None:
    t = _norm(text)
    for phrase in sorted(VAGUE_PHRASES, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", t):
            return phrase, VAGUE_PHRASES[phrase]
    return None


def parse_quantity(text: str | None) -> Quantity:
    """Parse a spoken/written quantity phrase deterministically."""
    if text is None or not text.strip():
        return Quantity(text=text or "", kind=QuantityKind.UNKNOWN)
    raw = text.strip()
    vague = find_vague_phrase(raw)
    if vague:
        return Quantity(text=raw, kind=QuantityKind.VAGUE, vague_reason=vague[1])

    t = _norm(raw)
    if m := _RANGE_RE.match(t):
        unit, _ = _match_unit(m.group(3))
        return Quantity(
            text=raw, kind=QuantityKind.RANGE,
            value=_to_decimal(m.group(1)), value_max=_to_decimal(m.group(2)),
            unit=unit, unit_ambiguous=unit in AMBIGUOUS_UNITS,
        )
    value: Decimal | None = None
    rest = t
    if m := _NUM_RE.match(t):
        value, rest = _to_decimal(m.group(1)), m.group(2)
    else:
        first, _, remainder = t.partition(" ")
        if first in NUMBER_WORDS:
            value, rest = NUMBER_WORDS[first], remainder
            # "dedh do" etc. are not supported -> treat as text
    if value is None:
        return Quantity(text=raw, kind=QuantityKind.UNKNOWN)
    unit, _ = _match_unit(rest)
    if unit is None and rest:
        # number with an unrecognised unit: keep the number but no unit
        unit = None
    return Quantity(
        text=raw, kind=QuantityKind.EXACT, value=value,
        unit=unit, unit_ambiguous=unit in AMBIGUOUS_UNITS,
    )


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP).normalize()


class ScaledQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original: Quantity
    scaled_value: Decimal | None
    scaled_value_max: Decimal | None
    scaled: bool
    note: str | None = None


def scale_quantity(q: Quantity, factor: Decimal) -> ScaledQuantity:
    if factor <= 0:
        raise ValueError("factor must be positive")
    if q.kind == QuantityKind.EXACT and q.value is not None:
        return ScaledQuantity(original=q, scaled_value=_q(q.value * factor),
                              scaled_value_max=None, scaled=True)
    if q.kind == QuantityKind.RANGE and q.value is not None and q.value_max is not None:
        return ScaledQuantity(original=q, scaled_value=_q(q.value * factor),
                              scaled_value_max=_q(q.value_max * factor), scaled=True)
    note = (f"Not scaled: '{q.text}' is {q.vague_reason}. Adjust by taste."
            if q.kind == QuantityKind.VAGUE else "Not scaled: amount unknown.")
    return ScaledQuantity(original=q, scaled_value=None, scaled_value_max=None,
                          scaled=False, note=note)
