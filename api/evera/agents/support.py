"""Policy & Support agent: grounded policy answers, booking status, cancellations,
complaints with human handoff (support ticket)."""
from __future__ import annotations

import re

from sqlalchemy import insert

from ..core import llm
from ..core.db import get_engine, new_id, now, support_tickets
from ..core.pii import mask
from ..tools import bookings as booking_tools
from ..tools import policy as policy_tool
from . import actions
from .base import Context, Reply
from .messages import t

URGENT = re.compile(r"harass\w*|threat\w*|unsafe|danger|emergency|assault|touch\w*|chor|stole|"
                    r"misbehav\w*|khatra|darr", re.I)
NAME = "support"
# Which policy line is relevant to which kind of complaint.
COMPLAINT_POLICY = [
    (re.compile(r"overcharg\w*|charged more|zyada paise|extra paise|more than the quote", re.I),
     "charging above the confirmed quote is not allowed report"),
    (re.compile(r"left without|incomplete|adhoora|adhura|not fixed|without fixing", re.I),
     "partial refund work left incomplete review support 48 hours"),
    (re.compile(r"nahi aaya|didn'?t come|did not come|no-?show|never came|nobody came|late", re.I),
     "full refund provider does not arrive within 60 minutes no-show"),
    (re.compile(r"deducted|kat gay?e|payment failed|fail ho", re.I),
     "money deducted payment failed auto-reversed within 24 hours"),
]


def answer_policy(ctx: Context) -> Reply:
    with ctx.tracer.step("tool", "retrieve_policy", {"question": ctx.message}) as s:
        hits = policy_tool.retrieve(ctx.message)
        s["result"] = [f"{h['section']}: {h['score']}" for h in hits]
    hits = [h for h in hits if h["score"] >= policy_tool.MIN_SCORE]
    if not hits:
        ctx.tracer.add("guard", "grounding.no_source", "no policy line matched; refusing to guess", status="fixed")
        return Reply(t("policy_not_found", ctx.lang), NAME)
    cards = [{"type": "policy_sources", "items": [{"section": h["section"], "text": h["text"]} for h in hits]}]
    text = _compose(ctx, hits)
    return Reply(text, NAME, cards=cards)


def _compose(ctx: Context, hits: list[dict]) -> str:
    """LLM writes a short answer using ONLY the retrieved lines; template if no LLM."""
    sources = "\n".join(f"[{h['section']}] {h['text']}" for h in hits)
    lang_name = "Roman Urdu (Urdu written in English letters)" if ctx.lang in ("roman_ur", "ur") else "English"
    try:
        result = llm.complete([
            {"role": "system", "content":
                "You are Evera's Policy & Support agent. Answer the customer's question using ONLY the policy "
                "lines given. If they do not answer it, say it is not covered and offer human support "
                f"(9am-9pm). Reply in {lang_name}, in at most 3 short sentences of plain text. No markdown, no "
                "headings, no bullet points, no dashes, no hashtags, no emojis. "
                "Keep every number, time and amount exactly as written.\n\nPolicy lines:\n" + sources},
            {"role": "user", "content": ctx.message[:800]},
        ], ctx.tracer, purpose="policy_answer", max_tokens=220, temperature=0.1)
        return clean_text(result.text)
    except llm.LLMUnavailable:
        lead = "Sahulat policy ke mutabiq:" if ctx.lang in ("roman_ur", "ur") else "Per Sahulat policy:"
        return lead + " " + " ".join(h["text"] for h in hits[:2])


def clean_text(text: str) -> str:
    """Plain chat text: no markdown headings, bullets, bold marks or hashtags."""
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", text, flags=re.M)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"(?<!\w)#(\w+)", r"\1", text)
    text = re.sub(r"\s*\n\s*", " ", text).strip()
    return re.sub(r"\s{2,}", " ", text)


def booking_status(ctx: Context) -> Reply:
    bid = ctx.parsed.booking_id
    if not bid:
        return Reply(t("ask_booking_id", ctx.lang), NAME)
    with ctx.tracer.step("tool", "lookup_booking", {"booking_id": bid}) as s:
        own = booking_tools.get_own_booking(ctx.user["id"], bid) if bid.startswith("EV") else None
        old = booking_tools.lookup_historic(bid) if bid.startswith("B") else None
        s["result"] = "found" if (own or old) else "not found"
    if own:
        when = booking_tools.slot_label(own["date"], own["slot"])
        return Reply(t("status_own", ctx.lang, booking_id=bid, service=own["service"], provider=own["provider"],
                       when=when, status=own["status"]), NAME,
                     cards=[{"type": "booking", "booking": {**own, "when": when}}])
    if old:
        yes_no = ("Haan" if old["refund_eligible"] else "Nahi") if ctx.lang in ("roman_ur", "ur") else \
            ("Yes" if old["refund_eligible"] else "No")
        text = t("status_historic", ctx.lang, booking_id=bid, service=old["service"], area=old["area"],
                 date=old["scheduled_for"], status=old["status"], eligible=yes_no)
        hits = policy_tool.retrieve("refund original payment method working days")
        if old["refund_eligible"] and hits:
            text += " " + hits[0]["text"]
        return Reply(text, NAME, cards=[{"type": "historic_booking", "booking": old}])
    ctx.tracer.add("guard", "grounding.not_found", f"{bid} not in records; no guessing", status="fixed")
    return Reply(t("booking_not_found", ctx.lang, booking_id=bid), NAME)


def cancel(ctx: Context) -> Reply:
    bid = ctx.parsed.booking_id
    if not bid:
        return Reply(t("ask_booking_id", ctx.lang), NAME)
    if bid.startswith("B"):
        if not booking_tools.lookup_historic(bid):
            return Reply(t("booking_not_found", ctx.lang, booking_id=bid), NAME)
        ticket = _ticket(ctx, "cancellation", urgent=False)
        return Reply(t("cancel_historic", ctx.lang, booking_id=bid, ticket=ticket), NAME,
                     cards=[{"type": "ticket", "ticket_id": ticket, "urgent": False}])
    own = booking_tools.get_own_booking(ctx.user["id"], bid)
    if not own:
        return Reply(t("booking_not_found", ctx.lang, booking_id=bid), NAME)
    if own["status"] != "confirmed":
        return Reply(t("status_own", ctx.lang, booking_id=bid, service=own["service"], provider=own["provider"],
                       when=booking_tools.slot_label(own["date"], own["slot"]), status=own["status"]), NAME)
    quote = booking_tools.cancellation_quote(own)
    if quote["started"]:
        return Reply("This booking's time has already passed, so it cannot be cancelled here."
                     if ctx.lang == "en" else "Is booking ka waqt guzar chuka hai, yahan cancel nahi ho sakti.", NAME)
    when = booking_tools.slot_label(own["date"], own["slot"])
    fee_text = (f" (late fee PKR {quote['fee']})" if ctx.lang == "en" else f" (late fee PKR {quote['fee']})") \
        if quote["fee"] else ""
    action_id = actions.create(ctx, "cancel", {"booking_id": bid, "refund": quote["refund"]})
    return Reply(t("confirm_cancel", ctx.lang, booking_id=bid, service=own["service"], when=when,
                   refund=quote["refund"], fee_text=fee_text), NAME,
                 cards=[{"type": "confirmation", "action_id": action_id, "kind": "cancel",
                         "summary": {"booking_id": bid, "service": own["service"], "when": when,
                                     "refund": quote["refund"], "fee": quote["fee"]}}],
                 suggestions=["Yes, confirm", "No"] if ctx.lang == "en" else ["Haan, confirm", "Nahi"])


def complaint(ctx: Context) -> Reply:
    urgent = bool(URGENT.search(ctx.message))
    ticket = _ticket(ctx, "safety" if urgent else "complaint", urgent=urgent)
    if urgent:
        return Reply(t("ticket_urgent", ctx.lang, ticket=ticket), NAME,
                     cards=[{"type": "ticket", "ticket_id": ticket, "urgent": True}])
    hits = []
    for pattern, query in COMPLAINT_POLICY:
        if pattern.search(ctx.message):
            hits = policy_tool.retrieve(query, k=1)
            break
    extra = hits[0]["text"] if hits else ""
    return Reply(t("ticket", ctx.lang, ticket=ticket, extra=extra).strip(), NAME,
                 cards=[{"type": "ticket", "ticket_id": ticket, "urgent": False}] +
                       ([{"type": "policy_sources", "items": [{"section": hits[0]["section"],
                                                              "text": hits[0]["text"]}]}] if hits else []))


def _ticket(ctx: Context, category: str, urgent: bool) -> str:
    ticket = new_id("TK", 6)
    with ctx.tracer.step("tool", "human_handoff.create_ticket", {"category": category, "urgent": urgent}) as s:
        with get_engine().begin() as conn:
            conn.execute(insert(support_tickets).values(
                id=ticket, user_id=ctx.user["id"], session_id=ctx.session_id, category=category,
                message=mask(ctx.message)[:1000], urgent=urgent, status="open", created_at=now()))
        s["result"] = ticket
    return ticket


def my_bookings(ctx: Context) -> Reply:
    with ctx.tracer.step("tool", "list_bookings", None) as s:
        items = booking_tools.list_bookings(ctx.user["id"])
        s["result"] = f"{len(items)} bookings"
    if not items:
        return Reply(t("no_bookings", ctx.lang), NAME)
    for b in items:
        b["when"] = booking_tools.slot_label(b["date"], b["slot"])
    return Reply(t("my_bookings", ctx.lang), NAME, cards=[{"type": "bookings", "items": items}])
