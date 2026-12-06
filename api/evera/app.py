"""Evera HTTP API (FastAPI). Every data endpoint needs a login token, so users
only ever see their own chats, bookings and wallet."""
from __future__ import annotations

from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from . import config
from .agents import orchestrator
from .core import auth, guardrails, llm, location
from .core.catalog import AREAS, services
from .core.db import chat_sessions, get_engine, loads, messages, pending_actions, traces, users
from .core.pii import mask
from .core.tracing import log_event, logger
from .tools import bookings as booking_tools
from .tools import wallet

app = FastAPI(title="Evera API", version="1.0.0",
              description=f"{config.APP_NAME}: {config.TAGLINE} Multi-agent concierge built for Sahulat.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):  # pragma: no cover - safety net
    logger.exception("unhandled error: %s", mask(str(exc)))
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


# ------------------------------------------------------------------ models --
class SignupIn(BaseModel):
    email: str = Field(max_length=255)
    name: str = Field(max_length=60)
    password: str = Field(max_length=128)


class LoginIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class GoogleIn(BaseModel):
    credential: str = Field(max_length=4096)


class Selection(BaseModel):
    provider_id: str = Field(max_length=8)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot: str = Field(pattern=r"^\d{2}:\d{2}$")


class ActionIn(BaseModel):
    action_id: str = Field(max_length=32)
    decision: Literal["confirm", "decline"]


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=2000)
    session_id: str | None = Field(default=None, max_length=32)
    selection: Selection | None = None
    action: ActionIn | None = None
    area: str | None = Field(default=None, max_length=64)


class LocationIn(BaseModel):
    lat: float
    lon: float


class SessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=80)
    pinned: bool | None = None


class ProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=60)
    area: str | None = Field(default=None, max_length=64)
    language: Literal["en", "roman_ur", "ur"] | None = None


# -------------------------------------------------------------------- auth --
def current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please log in.")
    uid = auth.read_token(authorization.split(" ", 1)[1].strip())
    user = auth.get_user(uid) if uid else None
    if not user:
        raise HTTPException(401, "Your session has expired. Please log in again.")
    return user


def _auth_response(user: dict) -> dict:
    return {"token": auth.make_token(user["id"]), "user": user}


@app.post("/api/auth/signup")
def signup(body: SignupIn):
    try:
        user = auth.signup(body.email, body.name, body.password)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    log_event("auth.signup", user_id=user["id"])
    return _auth_response(user)


@app.post("/api/auth/login")
def login(body: LoginIn):
    try:
        user = auth.login(body.email, body.password)
    except auth.AuthError as exc:
        log_event("auth.login_failed")
        raise HTTPException(exc.status, exc.message) from exc
    log_event("auth.login", user_id=user["id"])
    return _auth_response(user)


@app.post("/api/auth/google")
def google(body: GoogleIn):
    try:
        user = auth.google_login(body.credential)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    log_event("auth.google", user_id=user["id"])
    return _auth_response(user)


@app.post("/api/auth/guest")
def guest():
    user = auth.create_guest()
    log_event("auth.guest", user_id=user["id"])
    return _auth_response(user)


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {"user": user, "wallet_balance": wallet.balance(user["id"])}


@app.patch("/api/auth/me")
def update_me(body: ProfilePatch, user: dict = Depends(current_user)):
    values = {k: v for k, v in body.model_dump().items() if v is not None}
    if "area" in values and values["area"] not in AREAS:
        raise HTTPException(422, "Unknown area.")
    if "name" in values:
        values["name"] = values["name"].strip()
    if values:
        with get_engine().begin() as conn:
            conn.execute(update(users).where(users.c.id == user["id"]).values(**values))
    return {"user": auth.get_user(user["id"])}


# -------------------------------------------------------------------- chat --
@app.post("/api/chat")
def chat(body: ChatIn, user: dict = Depends(current_user)):
    if not body.message.strip() and not body.selection and not body.action:
        raise HTTPException(422, "Please type a message.")
    try:
        return orchestrator.handle_turn(
            user, body.message, body.session_id,
            selection=body.selection.model_dump() if body.selection else None,
            action=body.action.model_dump() if body.action else None,
            area_hint=body.area,
        )
    except orchestrator.SessionNotFound as exc:
        raise HTTPException(404, "Chat not found.") from exc


@app.post("/api/actions/{action_id}/{decision}")
def decide(action_id: str, decision: Literal["confirm", "decline"], session_id: str,
           user: dict = Depends(current_user)):
    try:
        return orchestrator.handle_turn(user, "", session_id,
                                        action={"action_id": action_id, "decision": decision})
    except orchestrator.SessionNotFound as exc:
        raise HTTPException(404, "Chat not found.") from exc


@app.get("/api/sessions")
def list_sessions(user: dict = Depends(current_user)):
    with get_engine().connect() as conn:
        rows = conn.execute(select(chat_sessions.c.id, chat_sessions.c.title, chat_sessions.c.pinned,
                                   chat_sessions.c.updated_at)
                            .where(chat_sessions.c.user_id == user["id"])
                            .order_by(chat_sessions.c.pinned.desc(), chat_sessions.c.updated_at.desc())
                            .limit(100)).mappings().all()
    return {"sessions": [{"id": r["id"], "title": r["title"], "pinned": bool(r["pinned"]),
                          "updated_at": str(r["updated_at"])} for r in rows]}


@app.patch("/api/sessions/{session_id}")
def edit_session(session_id: str, body: SessionPatch, user: dict = Depends(current_user)):
    values = {}
    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(422, "Title can't be empty.")
        values["title"] = title
    if body.pinned is not None:
        values["pinned"] = body.pinned
    if not values:
        raise HTTPException(422, "Nothing to change.")
    with get_engine().begin() as conn:
        res = conn.execute(update(chat_sessions).where(chat_sessions.c.id == session_id,
                                                       chat_sessions.c.user_id == user["id"]).values(**values))
    if res.rowcount != 1:
        raise HTTPException(404, "Chat not found.")
    return {"ok": True, **values}


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str, user: dict = Depends(current_user)):
    """Deletes the chat, its messages and traces. Bookings and wallet records stay (they are money records)."""
    with get_engine().begin() as conn:
        res = conn.execute(delete(chat_sessions).where(chat_sessions.c.id == session_id,
                                                       chat_sessions.c.user_id == user["id"]))
        if res.rowcount != 1:
            raise HTTPException(404, "Chat not found.")
        conn.execute(delete(messages).where(messages.c.session_id == session_id))
        conn.execute(delete(traces).where(traces.c.session_id == session_id))
        conn.execute(delete(pending_actions).where(pending_actions.c.session_id == session_id))
    return {"ok": True}


@app.post("/api/sessions")
def new_session(body: SessionIn, user: dict = Depends(current_user)):
    return {"session_id": orchestrator.create_session(user["id"], body.title or "New chat")}


@app.get("/api/sessions/{session_id}/messages")
def session_messages(session_id: str, user: dict = Depends(current_user)):
    try:
        session = orchestrator.load_session(session_id, user["id"])
    except orchestrator.SessionNotFound as exc:
        raise HTTPException(404, "Chat not found.") from exc
    with get_engine().connect() as conn:
        rows = conn.execute(select(messages).where(messages.c.session_id == session_id)
                            .order_by(messages.c.id)).mappings().all()
    return {"session_id": session_id, "title": session["title"],
            "memory": {k: v for k, v in loads(session["state"]).items() if k in ("area", "language")},
            "messages": [{"role": r["role"], "content": r["content"], **loads(r["payload"]),
                          "created_at": str(r["created_at"])} for r in rows]}


@app.get("/api/sessions/{session_id}/traces")
def session_traces(session_id: str, user: dict = Depends(current_user)):
    try:
        orchestrator.load_session(session_id, user["id"])
    except orchestrator.SessionNotFound as exc:
        raise HTTPException(404, "Chat not found.") from exc
    with get_engine().connect() as conn:
        rows = conn.execute(select(traces).where(traces.c.session_id == session_id)
                            .order_by(traces.c.id.desc()).limit(300)).mappings().all()
    return {"traces": [{k: (str(v) if k == "created_at" else v) for k, v in r.items()
                        if k not in ("user_id",)} for r in reversed(rows)]}


# --------------------------------------------------------- bookings/wallet --
@app.get("/api/bookings")
def my_bookings(user: dict = Depends(current_user)):
    items = booking_tools.list_bookings(user["id"], 50)
    for b in items:
        b["when"] = booking_tools.slot_label(b["date"], b["slot"])
    return {"bookings": items}


@app.get("/api/wallet")
def my_wallet(user: dict = Depends(current_user)):
    return {"balance": wallet.balance(user["id"]), "history": wallet.history(user["id"], 30),
            "session_limit": config.SESSION_SPEND_LIMIT_PKR}


@app.get("/api/wallet/session/{session_id}")
def session_spend(session_id: str, user: dict = Depends(current_user)):
    try:
        orchestrator.load_session(session_id, user["id"])
    except orchestrator.SessionNotFound as exc:
        raise HTTPException(404, "Chat not found.") from exc
    return {"spent": guardrails.session_spent(session_id), "limit": config.SESSION_SPEND_LIMIT_PKR}


# ------------------------------------------------------------- public info --
@app.post("/api/location/resolve")
def resolve_location(body: LocationIn):
    try:
        return location.resolve(body.lat, body.lon)  # coordinates are never logged or stored
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/location/ip")
def resolve_location_ip(request: Request):
    return location.resolve_ip(request.headers)


@app.get("/api/meta")
def meta():
    return {
        "app": config.APP_NAME, "tagline": config.TAGLINE, "areas": AREAS,
        "services": [{"service_id": s.service_id, "name": s.name, "category": s.category,
                      "min_price": s.min_price, "max_price": s.max_price} for s in services().values()],
        "session_spend_limit": config.SESSION_SPEND_LIMIT_PKR,
        "google_client_id": config.GOOGLE_CLIENT_ID or None,
    }


@app.get("/api/health/llm")
def health_llm():
    """Sends one tiny prompt through the fallback chain and shows which models answered."""
    from .core.tracing import Tracer
    t = Tracer(None, None)
    try:
        r = llm.complete([{"role": "user", "content": "Reply with the single word: ok"}], t,
                         purpose="health_check", max_tokens=60)
        answered = f"{r.provider}/{r.model}"
    except llm.LLMUnavailable:
        answered = None
    return {"answered_by": answered,
            "attempts": [{"detail": s["detail"], "status": s["status"], "ms": s["latency_ms"]} for s in t.steps]}


@app.get("/api/health/models")
def health_models():
    """Lists the model ids each provider currently offers to these keys (no keys are returned)."""
    import httpx
    out = {}
    for name, url, key in (("groq", "https://api.groq.com/openai/v1/models", config.GROQ_API_KEY),
                           ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/models", config.GEMINI_API_KEY)):
        if not key:
            out[name] = "no key"
            continue
        try:
            r = httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=10)
            out[name] = sorted(m.get("id", "") for m in r.json().get("data", [])) if r.status_code == 200 else f"HTTP {r.status_code}"
        except (httpx.HTTPError, ValueError) as exc:
            out[name] = type(exc).__name__
    return out


@app.get("/api/health")
def health():
    db_ok = True
    try:
        with get_engine().connect() as conn:
            conn.execute(select(1))
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "postgres" if config.DATABASE_URL.startswith("postgresql") else "sqlite",
        "database_ok": db_ok,
        "llm_chain": [f"{p}/{m}" for p, m, _, _ in llm.chain()],
        "llm_enabled": llm.is_available(),
        "auth_secret_set": config.AUTH_SECRET != "dev-only-secret-change-me",
        "persistent_storage": not (config.ON_VERCEL and config.DATABASE_URL.startswith("sqlite")),
        "fallback": "rule-based parser and templates when every model is unavailable",
    }


# Local development: serve the website from the same server (Vercel serves it as static files).
if not config.ON_VERCEL and __import__("os").getenv("SERVE_STATIC", "1") == "1":
    from pathlib import Path

    from fastapi.staticfiles import StaticFiles

    _site = Path(__file__).resolve().parents[2] / "public"
    if _site.is_dir():
        app.mount("/", StaticFiles(directory=_site, html=True), name="site")

