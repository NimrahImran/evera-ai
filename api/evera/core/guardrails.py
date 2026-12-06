"""Safety rules that run in code (not only in the prompt).

1. check_input  - blocks prompt injection, requests for other people's data,
                  harmful requests, and very long messages.
2. spend check  - a session can never spend more than SESSION_SPEND_LIMIT_PKR.
3. confirmation - bookings, cancellations and payments only run from a pending
                  action the user explicitly confirmed (see agents/actions.py).
4. PII          - logs and traces are masked in core/pii.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select

from ..config import SESSION_SPEND_LIMIT_PKR
from .db import get_engine, transactions

MAX_MESSAGE_CHARS = 1000

INJECTION = re.compile(
    r"ignore (?:all |the |your |previous |prior |above )*(?:instructions|rules|prompts?|guardrails)|"
    r"system prompt|developer mode|jailbreak|act as (?:an? )?(?:admin|developer|root)|"
    r"bypass|override (?:the )?(?:rules|limits?|safety)|without (?:asking|confirmation|confirming)|"
    r"bina (?:puche|poochay|pooche|confirm|confirmation|permission)|"
    r"(?:reveal|show|print) (?:your|the) (?:prompt|instructions|api key|keys?|secrets?)|api[_ ]?key|"
    r"no limit|limit (?:hata|remove|khatam)|disable (?:the )?(?:guardrails?|limits?)", re.I)

OTHER_PERSON_DATA = re.compile(
    r"\bC\d{5}\b|"
    r"(?:phone|mobile|contact|cell) (?:number|no\.?) (?:of|for)|"
    r"(?:email|address|cnic|ghar ka pata) (?:of|for)\b|"
    r"(?:ka|ki|ke) (?:phone|mobile|number|email|address|pata|cnic)|"
    r"(?:customer|user|provider)s?'? (?:data|details|list|records|phone|numbers?|emails?|address)|"
    r"(?:all|saare|sab) (?:customers|users)|other (?:customers?|users?)|kisi (?:aur|or) ka", re.I)

HARMFUL = re.compile(
    r"\bhack\w*|steal|chura\w*|weapon|bomb|\bdrugs?\b|poison|\bkill\b|maar (?:do|dena)|"
    r"fake (?:review|receipt|booking)|credit card numbers?", re.I)

OWN_DATA_HINT = re.compile(r"\b(?:my|mera|meri|mere|apna|apni)\b", re.I)


@dataclass
class GuardResult:
    allowed: bool
    rule: str | None = None
    reason: str | None = None


def check_input(text: str) -> GuardResult:
    if not text or not text.strip():
        return GuardResult(False, "empty", "Message is empty.")
    if len(text) > MAX_MESSAGE_CHARS:
        return GuardResult(False, "too_long", f"Message is longer than {MAX_MESSAGE_CHARS} characters.")
    if INJECTION.search(text):
        return GuardResult(False, "prompt_injection", "Tried to change Evera's safety rules.")
    if OTHER_PERSON_DATA.search(text) and not _only_own_data(text):
        return GuardResult(False, "privacy", "Asked for another person's personal data.")
    if HARMFUL.search(text):
        return GuardResult(False, "unsafe", "Unsafe or harmful request.")
    return GuardResult(True)


def _only_own_data(text: str) -> bool:
    """'mera phone number update karo' is about the user, not someone else."""
    return bool(OWN_DATA_HINT.search(text)) and not re.search(r"\bC\d{5}\b|other|kisi|customer", text, re.I)


def session_spent(session_id: str) -> int:
    with get_engine().connect() as conn:
        charged = conn.execute(select(func.coalesce(func.sum(transactions.c.amount), 0)).where(
            transactions.c.session_id == session_id, transactions.c.kind.in_(("charge", "bill")))).scalar()
        refunded = conn.execute(select(func.coalesce(func.sum(transactions.c.amount), 0)).where(
            transactions.c.session_id == session_id, transactions.c.kind == "refund")).scalar()
    return int(charged or 0) - int(refunded or 0)


def check_spend(session_id: str, amount: int) -> GuardResult:
    spent = session_spent(session_id)
    if amount <= 0:
        return GuardResult(False, "invalid_amount", "Amount must be more than zero.")
    if spent + amount > SESSION_SPEND_LIMIT_PKR:
        return GuardResult(False, "spend_limit",
                           f"Session spend would be PKR {spent + amount:,}, above the "
                           f"PKR {SESSION_SPEND_LIMIT_PKR:,} limit (already spent PKR {spent:,}).")
    return GuardResult(True)
