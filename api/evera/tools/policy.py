"""retrieve_policy tool: find the policy lines that answer a question (RAG retrieval).

The FAQ is split into one chunk per bullet, each tagged with its section.
Chunks are ranked with BM25 (a classic search-engine formula), plus a small
English/Roman-Urdu synonym list so "paise wapas" finds the Refunds section.
Pure Python: no heavy libraries, fast cold starts on Vercel.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from ..core.catalog import policy_text


@dataclass(frozen=True)
class Chunk:
    section: str
    text: str


SYNONYMS = {
    "wapas": "refund", "wapis": "refund", "paise": "refund money", "paisay": "refund money",
    "refund": "refund refunds", "radd": "cancel", "cancel": "cancel cancellation",
    "cancellation": "cancel cancellation", "reschedule": "reschedule rescheduling", "fee": "fee charge",
    "nahi": "not", "aaya": "arrive", "aye": "arrive", "aaye": "arrive", "aya": "arrive", "came": "arrive",
    "late": "late arrive", "adhoora": "incomplete", "adhura": "incomplete", "kaam": "work",
    "kat": "deducted", "kate": "deducted", "deduct": "deducted", "failed": "failed payment",
    "fail": "failed payment", "jazzcash": "payment accepted", "easypaisa": "payment accepted",
    "raast": "payment accepted", "card": "card payment", "cash": "cash payment",
    "methods": "accepted payment", "method": "accepted payment",
    "zyada": "above charging", "overcharged": "charging above quote report", "quote": "quote price",
    "price": "price range quote", "qeemat": "price", "verified": "verified id checks",
    "female": "female provider", "aurat": "female provider", "khatoon": "female provider",
    "safe": "safety", "support": "support human", "insaan": "human support", "timing": "hours",
    "hours": "hours support", "kab": "hours within", "kitne": "days within", "din": "days",
    "plumber": "provider", "electrician": "provider", "provider": "provider",
    "doctor": "health", "tutor": "education", "rated": "rated completed",
}
_STOP = {"the", "a", "an", "is", "to", "of", "and", "or", "if", "for", "my", "i", "me", "do", "can",
         "will", "be", "it", "in", "on", "ka", "ki", "ke", "ko", "se", "hai", "hain", "kya", "agar",
         "toh", "mein", "main", "mera", "meri", "mujhe", "milega", "milegi", "what", "how"}


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out: list[str] = []
    for w in words:
        if w in _STOP:
            continue
        out.append(w)
        out.extend(SYNONYMS.get(w, "").split())
    return out


@lru_cache(maxsize=1)
def chunks() -> list[Chunk]:
    section = "General"
    out: list[Chunk] = []
    for line in policy_text().splitlines():
        line = line.strip()
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("- "):
            out.append(Chunk(section, line[2:].strip()))
    return out


@lru_cache(maxsize=1)
def _index():
    docs = [_tokens(f"{c.section} {c.text}") for c in chunks()]
    df = Counter(t for d in docs for t in set(d))
    avg = sum(len(d) for d in docs) / max(len(docs), 1)
    return docs, df, avg


def retrieve(question: str, k: int = 3, k1: float = 1.4, b: float = 0.7) -> list[dict]:
    docs, df, avg = _index()
    q = _tokens(question)
    n = len(docs)
    scored = []
    for chunk, doc in zip(chunks(), docs, strict=True):
        tf = Counter(doc)
        score = 0.0
        for term in set(q):
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * len(doc) / avg))
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda x: -x[0])
    return [{"section": c.section, "text": c.text, "score": round(s, 3)} for s, c in scored[:k]]


MIN_SCORE = 1.5  # below this we say "not in the policy" instead of guessing
