"""Explicit confirmation before any booking, cancellation or payment.

Agents never call create_booking / charge directly. They create a *pending
action* and show a confirmation card. Only `confirm()` (the user's "Yes"
button or a clear "haan/yes") runs the real tool, after the guardrails.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import insert, select, update

from ..config import PENDING_ACTION_TTL_MINUTES, PKT, SESSION_SPEND_LIMIT_PKR, now_pkt
from ..core import guardrails
from ..core.catalog import services
from ..core.db import dumps, get_engine, loads, new_id, now, pending_actions
from ..tools import bookings as booking_tools
from ..tools import wallet
from .base import Context, Reply
from .messages import t


def create(ctx: Context, kind: str, payload: dict) -> str:
    """Store a pending action (older pending ones in this session are expired)."""
    action_id = new_id("A", 10)
    with get_engine().begin() as conn:
        conn.execute(update(pending_actions).where(
            pending_actions.c.session_id == ctx.session_id, pending_actions.c.status == "pending"
        ).values(status="expired"))
        conn.execute(insert(pending_actions).values(
            id=action_id, user_id=ctx.user["id"], session_id=ctx.session_id, kind=kind,
            payload=dumps(payload), status="pending", created_at=now()))
    ctx.tracer.add("guard", "confirmation.required", {"action_id": action_id, "kind": kind})
    return action_id


def latest_pending(session_id: str) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(select(pending_actions).where(
            pending_actions.c.session_id == session_id, pending_actions.c.status == "pending"
        ).order_by(pending_actions.c.created_at.desc())).mappings().first()
    return dict(row) if row else None


def expire_pending(session_id: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(update(pending_actions).where(
            pending_actions.c.session_id == session_id, pending_actions.c.status == "pending"
        ).values(status="expired"))


def _get(action_id: str, user_id: str) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(select(pending_actions).where(
            pending_actions.c.id == action_id, pending_actions.c.user_id == user_id)).mappings().first()
    return dict(row) if row else None


def _set_status(action_id: str, status: str) -> bool:
    """Atomic: only a still-pending action can change, so a double click books once."""
    with get_engine().begin() as conn:
        res = conn.execute(update(pending_actions).where(
            pending_actions.c.id == action_id, pending_actions.c.status == "pending").values(status=status))
    return res.rowcount == 1


def _is_expired(row: dict) -> bool:
    created = row["created_at"]
    if isinstance(created, str):
        created = datetime.fromisoformat(created)
    if created.tzinfo is None:
        created = created.replace(tzinfo=PKT)
    return now_pkt() - created > timedelta(minutes=PENDING_ACTION_TTL_MINUTES)


def confirm(ctx: Context, action_id: str | None = None) -> Reply:
    row = _get(action_id, ctx.user["id"]) if action_id else latest_pending(ctx.session_id)
    if not row or row["status"] != "pending" or row["session_id"] != ctx.session_id:
        ctx.tracer.add("guard", "confirmation.missing", {"action_id": action_id}, status="blocked")
        return Reply(t("no_pending", ctx.lang), "orchestrator")
    if _is_expired(row):
        _set_status(row["id"], "expired")
        ctx.tracer.add("guard", "confirmation.expired", {"action_id": row["id"]}, status="blocked")
        return Reply(t("expired", ctx.lang), "orchestrator")
    payload = loads(row["payload"])
    kind = row["kind"]
    ctx.tracer.add("guard", "confirmation.received", {"action_id": row["id"], "kind": kind})

    if kind in ("book", "pay_bill"):
        spend = guardrails.check_spend(ctx.session_id, int(payload["amount"]))
        ctx.tracer.add("guard", "spend_limit.check", spend.reason or "within limit",
                       status="ok" if spend.allowed else "blocked")
        if not spend.allowed:
            _set_status(row["id"], "failed")
            spent = guardrails.session_spent(ctx.session_id)
            return Reply(t("spend_limit", ctx.lang, total=spent + int(payload["amount"]),
                           limit=SESSION_SPEND_LIMIT_PKR, spent=spent), "payment")
    if not _set_status(row["id"], "confirmed"):
        return Reply(t("no_pending", ctx.lang), "orchestrator")

    if kind == "book":
        return _do_book(ctx, row["id"], payload)
    if kind == "cancel":
        return _do_cancel(ctx, row["id"], payload)
    if kind == "pay_bill":
        return _do_bill(ctx, row["id"], payload)
    return Reply(t("error", ctx.lang), "orchestrator")


def decline(ctx: Context, action_id: str | None = None) -> Reply:
    row = _get(action_id, ctx.user["id"]) if action_id else latest_pending(ctx.session_id)
    if not row or row["status"] != "pending":
        return Reply(t("no_pending", ctx.lang), "orchestrator")
    _set_status(row["id"], "declined")
    ctx.tracer.add("guard", "confirmation.declined", {"action_id": row["id"]})
    return Reply(t("declined", ctx.lang), "orchestrator")


def _do_book(ctx: Context, action_id: str, p: dict) -> Reply:
    agent = "health" if services()[p["service_id"]].category == "Health" else "home_services"
    try:
        with ctx.tracer.step("tool", "create_booking", {k: p[k] for k in ("provider_id", "date", "slot", "area")}) as s:
            b = booking_tools.create_booking(ctx.user["id"], ctx.session_id, p["provider_id"],
                                             p["date"], p["slot"], p["area"])
            s["result"] = {"booking_id": b["booking_id"], "amount": b["amount"]}
        ctx.tracer.add("tool", "wallet_charge", {"amount": b["amount"], "reference": b["booking_id"]})
    except booking_tools.BookingError as exc:
        _set_status_force(action_id, "failed")
        if exc.code == "slot_taken":
            from .booking_agent import alternatives  # local import avoids a cycle
            return alternatives(ctx, p, t("slot_taken", ctx.lang), agent)
        if exc.code == "insufficient_balance":
            return Reply(t("insufficient", ctx.lang, balance=wallet.balance(ctx.user["id"]),
                           amount=p["amount"]), "payment")
        return Reply(exc.message, agent)
    ctx.remember(draft=None)
    when = booking_tools.slot_label(b["date"], b["slot"])
    return Reply(
        t("booked", ctx.lang, service=b["service"], provider=b["provider"], when=when,
          booking_id=b["booking_id"], amount=b["amount"], balance=b["wallet_balance"]),
        agent, cards=[{"type": "booking", "booking": {**b, "when": when}}],
        suggestions=["My bookings", "Refund policy?"] if ctx.lang == "en" else ["Meri bookings", "Refund policy?"],
    )


def _do_cancel(ctx: Context, action_id: str, p: dict) -> Reply:
    try:
        with ctx.tracer.step("tool", "cancel_booking", {"booking_id": p["booking_id"]}) as s:
            b = booking_tools.cancel_booking(ctx.user["id"], ctx.session_id, p["booking_id"])
            s["result"] = {"refund": b["refund"], "fee": b["fee"]}
    except booking_tools.BookingError as exc:
        _set_status_force(action_id, "failed")
        return Reply(exc.message, "support")
    return Reply(t("cancelled", ctx.lang, booking_id=b["booking_id"], refund=b["refund"],
                   balance=b["wallet_balance"]), "support",
                 cards=[{"type": "booking", "booking": {**b, "when": booking_tools.slot_label(b["date"], b["slot"])}}])


def _do_bill(ctx: Context, action_id: str, p: dict) -> Reply:
    ref = new_id("PAY", 6)
    try:
        with get_engine().begin() as conn:
            with ctx.tracer.step("tool", "wallet_charge", {"amount": p["amount"], "bill": p["bill"]}) as s:
                bal = wallet.charge(conn, ctx.user["id"], ctx.session_id, int(p["amount"]),
                                    p["bill"], ref, kind="bill")
                s["result"] = {"reference": ref}
    except wallet.WalletError:
        _set_status_force(action_id, "failed")
        return Reply(t("insufficient", ctx.lang, balance=wallet.balance(ctx.user["id"]), amount=p["amount"]),
                     "payment")
    ctx.remember(draft=None)
    return Reply(t("bill_paid", ctx.lang, bill=p["bill"], amount=int(p["amount"]), ref=ref, balance=bal),
                 "payment", cards=[{"type": "receipt", "reference": ref, "bill": p["bill"],
                                    "amount": int(p["amount"]), "wallet_balance": bal}])


def _set_status_force(action_id: str, status: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(update(pending_actions).where(pending_actions.c.id == action_id).values(status=status))
