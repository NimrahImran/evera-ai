"""Payment agent: wallet balance and bill payments, always behind the spend limit
and an explicit confirmation."""
from __future__ import annotations

from ..config import SESSION_SPEND_LIMIT_PKR
from ..core import guardrails
from ..core.catalog import BILL_CATEGORIES, services
from ..tools import wallet
from . import actions
from .base import Context, Reply
from .messages import t

NAME = "payment"


def wallet_info(ctx: Context) -> Reply:
    with ctx.tracer.step("tool", "wallet_balance", None) as s:
        bal = wallet.balance(ctx.user["id"])
        spent = guardrails.session_spent(ctx.session_id)
        s["result"] = {"balance": bal, "session_spent": spent}
    return Reply(t("wallet", ctx.lang, balance=bal, spent=spent, limit=SESSION_SPEND_LIMIT_PKR), NAME,
                 cards=[{"type": "wallet", "balance": bal, "session_spent": spent,
                         "limit": SESSION_SPEND_LIMIT_PKR, "history": wallet.history(ctx.user["id"], 5)}])


def pay_bill(ctx: Context) -> Reply:
    p = ctx.parsed
    draft = dict(ctx.state.get("draft") or {})
    if draft.get("agent") != NAME:
        draft = {"agent": NAME}
    sid = p.service_id if p.service_id and services()[p.service_id].category in BILL_CATEGORIES else None
    draft["service_id"] = sid or draft.get("service_id") or "S011"
    if p.amount:
        draft["amount"] = p.amount
    ctx.remember(draft=draft)
    bill = services()[draft["service_id"]].name
    amount = draft.get("amount")
    if not amount:
        return Reply(t("ask_bill_amount", ctx.lang, bill=bill), NAME)
    if not 50 <= int(amount) <= 100_000:
        draft.pop("amount", None)
        ctx.remember(draft=draft)
        return Reply(t("bad_amount", ctx.lang), NAME)
    spend = guardrails.check_spend(ctx.session_id, int(amount))
    ctx.tracer.add("guard", "spend_limit.precheck", spend.reason or "within limit",
                   status="ok" if spend.allowed else "blocked")
    if not spend.allowed:
        spent = guardrails.session_spent(ctx.session_id)
        ctx.remember(draft=None)
        return Reply(t("spend_limit", ctx.lang, total=spent + int(amount), limit=SESSION_SPEND_LIMIT_PKR,
                       spent=spent), NAME)
    action_id = actions.create(ctx, "pay_bill", {"bill": bill, "service_id": draft["service_id"],
                                                 "amount": int(amount)})
    return Reply(t("confirm_bill", ctx.lang, bill=bill, amount=int(amount)), NAME,
                 cards=[{"type": "confirmation", "action_id": action_id, "kind": "pay_bill",
                         "summary": {"bill": bill, "amount": int(amount),
                                     "wallet_balance": wallet.balance(ctx.user["id"])}}],
                 suggestions=["Yes, confirm", "No"] if ctx.lang == "en" else ["Haan, confirm", "Nahi"])
