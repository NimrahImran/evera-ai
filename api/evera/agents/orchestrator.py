"""Orchestrator: the receptionist. It checks safety, reads memory, understands the
message, hands off to the right specialist agent, then saves everything.

    guardrails -> memory -> intent parser -> handoff -> specialist -> save + trace
"""
from __future__ import annotations

from sqlalchemy import insert, select

from ..core import guardrails, nlu
from ..core.catalog import AREAS, HEALTH_CATEGORIES, providers
from ..core.db import chat_sessions, dumps, get_engine, loads, messages, new_id, now
from ..core.pii import mask
from ..core.tracing import Tracer, logger
from . import actions, payment, support
from .base import Context, Reply, save_state
from .booking_agent import HEALTH, HOME
from .messages import t

CONTINUE_INTENTS = {"provide_info", "select_option", "out_of_scope", "book_unknown"}


class SessionNotFound(Exception):
    pass


def create_session(user_id: str, title: str = "New chat") -> str:
    sid = new_id("S", 12)
    ts = now()
    with get_engine().begin() as conn:
        conn.execute(insert(chat_sessions).values(id=sid, user_id=user_id, title=title[:120], pinned=False,
                                                  state="{}", created_at=ts, updated_at=ts))
    return sid


def load_session(session_id: str, user_id: str) -> dict:
    with get_engine().connect() as conn:
        row = conn.execute(select(chat_sessions).where(chat_sessions.c.id == session_id,
                                                       chat_sessions.c.user_id == user_id)).mappings().first()
    if not row:
        raise SessionNotFound(session_id)
    return dict(row)


def handle_turn(user: dict, message: str, session_id: str | None = None, *,
                selection: dict | None = None, action: dict | None = None,
                area_hint: str | None = None) -> dict:
    message = (message or "").strip()
    if not session_id:
        session_id = create_session(user["id"], mask(message)[:60] or "New chat")
    session = load_session(session_id, user["id"])
    state = loads(session["state"])
    tracer = Tracer(session_id, user["id"])
    tracer.add("agent", "orchestrator.start", {"chars": len(message), "selection": bool(selection),
                                               "action": (action or {}).get("decision")})

    reply: Reply
    parsed = nlu.Parsed(language=state.get("language") or nlu.detect_language(message or "hi"))
    ctx = Context(user, session_id, message, parsed, state, tracer, selection)
    try:
        if area_hint:
            if area_hint in AREAS:
                ctx.remember(area=area_hint)
            else:
                tracer.add("guard", "area.validate", f"unknown area '{area_hint}' ignored", status="blocked")

        if action and action.get("action_id"):
            reply = (actions.confirm(ctx, action["action_id"]) if action.get("decision") == "confirm"
                     else actions.decline(ctx, action["action_id"]))
        elif selection:
            reply = _route_selection(ctx)
        else:
            reply = _route_message(ctx)
    except Exception as exc:  # never show a stack trace to the user
        logger.exception("turn failed: %s", mask(str(exc)))
        tracer.add("error", "orchestrator", f"{type(exc).__name__}: {exc}", status="error")
        reply = Reply(t("error", ctx.lang), "orchestrator")

    tracer.add("agent", f"{reply.agent}.reply", {"cards": [c["type"] for c in reply.cards]})
    save_state(session_id, user["id"], ctx.state)
    _save_messages(session_id, message, reply, selection, action)
    tracer.save()
    return {
        "session_id": session_id, "turn_id": tracer.turn_id, "reply": reply.text, "agent": reply.agent,
        "language": ctx.lang, "cards": reply.cards, "suggestions": reply.suggestions,
        "memory": {"area": ctx.area, "language": ctx.lang},
        "trace": tracer.steps, "usage": tracer.usage(),
    }


def _route_message(ctx: Context) -> Reply:
    guard = guardrails.check_input(ctx.message)
    ctx.tracer.add("guard", "input.check", guard.reason or "passed", status="ok" if guard.allowed else "blocked")
    if not guard.allowed:
        lang = nlu.detect_language(ctx.message or "")
        ctx.parsed.language = lang
        ctx.remember(language=lang)
        actions.expire_pending(ctx.session_id)
        return Reply(t(f"blocked_{guard.rule}", lang), "guardrail")

    pending = actions.latest_pending(ctx.session_id)
    context = {"area": ctx.area, "draft": {k: v for k, v in (ctx.state.get("draft") or {}).items()
                                           if k != "options"}}
    parsed = nlu.parse(ctx.message, ctx.tracer, context, allow_yes_no=bool(pending))
    ctx.parsed = parsed
    if parsed.language != ctx.state.get("language"):
        ctx.remember(language=parsed.language)
    intent = parsed.intent

    if intent == "confirm":
        return _handoff(ctx, "actions", lambda: actions.confirm(ctx))
    if intent == "decline":
        return _handoff(ctx, "actions", lambda: actions.decline(ctx))
    if pending:  # the user moved on: an old confirmation must not be reusable
        actions.expire_pending(ctx.session_id)
        ctx.tracer.add("guard", "confirmation.expired", "user changed topic", status="fixed")

    draft_agent = (ctx.state.get("draft") or {}).get("agent")
    if intent in CONTINUE_INTENTS and draft_agent and (
            parsed.area or parsed.date or parsed.time or parsed.day_part or parsed.choice or
            parsed.amount or nlu.find_amount(ctx.message)):
        if draft_agent == "payment":
            if not parsed.amount:
                parsed.amount = nlu.find_amount(ctx.message)
            return _handoff(ctx, "payment", lambda: payment.pay_bill(ctx))
        agent = HEALTH if draft_agent == "health" else HOME
        return _handoff(ctx, agent.name, lambda: agent.handle(ctx))

    if intent == "book_health":
        return _handoff(ctx, "health", lambda: HEALTH.handle(ctx))
    if intent in ("book_home", "book_unknown"):
        return _handoff(ctx, "home_services", lambda: HOME.handle(ctx))
    if intent == "policy":
        return _handoff(ctx, "support", lambda: support.answer_policy(ctx))
    if intent == "booking_status":
        return _handoff(ctx, "support", lambda: support.booking_status(ctx))
    if intent == "cancel_booking":
        return _handoff(ctx, "support", lambda: support.cancel(ctx))
    if intent == "complaint":
        return _handoff(ctx, "support", lambda: support.complaint(ctx))
    if intent == "my_bookings":
        return _handoff(ctx, "support", lambda: support.my_bookings(ctx))
    if intent == "wallet":
        return _handoff(ctx, "payment", lambda: payment.wallet_info(ctx))
    if intent == "pay_bill":
        return _handoff(ctx, "payment", lambda: payment.pay_bill(ctx))
    if intent == "greeting":
        name = ctx.user.get("name") if not ctx.user.get("is_guest") else ""
        return Reply(t("greeting", ctx.lang, name=f" {name.split()[0]}" if name else ""), "orchestrator",
                     suggestions=_starter(ctx.lang))
    if intent == "thanks":
        return Reply(t("thanks", ctx.lang), "orchestrator")
    if intent == "provide_info" and parsed.area:
        ctx.remember(area=parsed.area)
        return Reply(t("area_saved", ctx.lang, area=parsed.area), "orchestrator", suggestions=_starter(ctx.lang))
    return Reply(t("out_of_scope", ctx.lang), "orchestrator", suggestions=_starter(ctx.lang))


def _route_selection(ctx: Context) -> Reply:
    sel = ctx.selection or {}
    prov = providers().get(str(sel.get("provider_id")))
    if not prov:
        ctx.tracer.add("guard", "selection.validate", "unknown provider", status="blocked")
        return Reply(t("error", ctx.lang), "orchestrator")
    agent = HEALTH if prov.category in HEALTH_CATEGORIES else HOME
    draft = dict(ctx.state.get("draft") or {})
    if draft.get("service_id") != prov.service_id:
        draft = {"agent": agent.name, "service_id": prov.service_id}
    draft["agent"] = agent.name
    ctx.remember(draft=draft)
    ctx.parsed = nlu.Parsed(intent="select_option", service_id=prov.service_id,
                            language=ctx.state.get("language") or "en")
    return _handoff(ctx, agent.name, lambda: agent.handle(ctx))


def _handoff(ctx: Context, to: str, run) -> Reply:
    ctx.tracer.add("handoff", f"orchestrator -> {to}", {"intent": ctx.parsed.intent,
                                                         "parser": ctx.parsed.source})
    return run()


def _starter(lang: str) -> list[str]:
    if lang in ("roman_ur", "ur"):
        return ["DHA mein kal subah AC repair", "Clifton mein doctor appointment", "Refund policy kya hai?",
                "Wallet balance"]
    return ["AC repair in DHA tomorrow morning", "Book a GP in Clifton", "What is the refund policy?",
            "Wallet balance"]


def _save_messages(session_id: str, message: str, reply: Reply, selection, action) -> None:
    user_text = message or (f"Selected {selection.get('date')} {selection.get('slot')}" if selection else
                            ("Confirmed" if (action or {}).get("decision") == "confirm" else "Declined"))
    ts = now()
    with get_engine().begin() as conn:
        conn.execute(insert(messages), [
            {"session_id": session_id, "role": "user", "content": user_text, "payload": None, "created_at": ts},
            {"session_id": session_id, "role": "assistant", "content": reply.text,
             "payload": dumps({"agent": reply.agent, "cards": reply.cards, "suggestions": reply.suggestions}),
             "created_at": ts},
        ])
