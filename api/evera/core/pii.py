"""Hide personal data (phone, email, CNIC, card numbers) before anything is logged."""
from __future__ import annotations

import re

_PATTERNS = [
    # Pakistani CNIC 12345-1234567-1
    (re.compile(r"\b\d{5}-?\d{7}-?\d\b"), "[CNIC]"),
    # card-like numbers (13-19 digits, optional spaces/dashes)
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[CARD]"),
    # emails
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[EMAIL]"),
    # Pakistani mobiles: 03XX-XXXXXXX, +92 3XX XXXXXXX, 923XXXXXXXXX
    (re.compile(r"(?:\+?92[\s-]?|0)3\d{2}[\s-]?\d{7}\b"), "[PHONE]"),
    # any other long digit run that looks like a phone
    (re.compile(r"\b\d{10,12}\b"), "[NUMBER]"),
]


def mask(text: str | None) -> str:
    if not text:
        return text or ""
    out = str(text)
    for pattern, label in _PATTERNS:
        out = pattern.sub(label, out)
    return out


def contains_pii(text: str | None) -> bool:
    return bool(text) and mask(text) != text
