"""Database tables and helpers (SQLAlchemy Core).

Works with Neon Postgres in production and SQLite on a laptop, so records
survive an app restart in both cases.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Index, Integer, MetaData, String, Table, Text,
    create_engine, event, text,
)
from sqlalchemy.pool import NullPool

from ..config import DATABASE_URL, now_pkt

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", String(32), primary_key=True),
    Column("email", String(255), unique=True, nullable=True),
    Column("name", String(120), nullable=False),
    Column("password_hash", String(255), nullable=True),
    Column("is_guest", Boolean, nullable=False, default=False),
    Column("area", String(64), nullable=True),
    Column("language", String(16), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

wallets = Table(
    "wallets", metadata,
    Column("user_id", String(32), primary_key=True),
    Column("balance", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

chat_sessions = Table(
    "chat_sessions", metadata,
    Column("id", String(32), primary_key=True),
    Column("user_id", String(32), nullable=False, index=True),
    Column("title", String(120), nullable=False),
    Column("pinned", Boolean, nullable=False, default=False),
    Column("state", Text, nullable=False, default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

messages = Table(
    "messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session_id", String(32), nullable=False, index=True),
    Column("role", String(16), nullable=False),  # user | assistant
    Column("content", Text, nullable=False),
    Column("payload", Text, nullable=True),      # cards, agent name (JSON)
    Column("created_at", DateTime(timezone=True), nullable=False),
)

bookings = Table(
    "bookings", metadata,
    Column("id", String(16), primary_key=True),
    Column("user_id", String(32), nullable=False, index=True),
    Column("session_id", String(32), nullable=True),
    Column("service_id", String(8), nullable=False),
    Column("service_name", String(80), nullable=False),
    Column("category", String(40), nullable=False),
    Column("provider_id", String(8), nullable=False),
    Column("provider_name", String(120), nullable=False),
    Column("area", String(64), nullable=False),
    Column("date", String(10), nullable=False),
    Column("slot", String(5), nullable=False),
    Column("amount", Integer, nullable=False),
    Column("status", String(16), nullable=False),  # confirmed | cancelled
    Column("refund_amount", Integer, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("cancelled_at", DateTime(timezone=True), nullable=True),
)
# A provider slot can only hold one confirmed booking (stops double booking).
Index(
    "uq_active_slot", bookings.c.provider_id, bookings.c.date, bookings.c.slot,
    unique=True,
    postgresql_where=text("status = 'confirmed'"),
    sqlite_where=text("status = 'confirmed'"),
)

transactions = Table(
    "transactions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(32), nullable=False, index=True),
    Column("session_id", String(32), nullable=True, index=True),
    Column("kind", String(16), nullable=False),  # charge | refund | bill
    Column("amount", Integer, nullable=False),    # always positive
    Column("description", String(200), nullable=False),
    Column("reference", String(32), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

pending_actions = Table(
    "pending_actions", metadata,
    Column("id", String(32), primary_key=True),
    Column("user_id", String(32), nullable=False),
    Column("session_id", String(32), nullable=False, index=True),
    Column("kind", String(24), nullable=False),  # book | cancel | pay_bill
    Column("payload", Text, nullable=False),
    Column("status", String(16), nullable=False),  # pending|confirmed|declined|expired|failed
    Column("created_at", DateTime(timezone=True), nullable=False),
)

support_tickets = Table(
    "support_tickets", metadata,
    Column("id", String(16), primary_key=True),
    Column("user_id", String(32), nullable=False),
    Column("session_id", String(32), nullable=True),
    Column("category", String(40), nullable=False),
    Column("message", Text, nullable=False),  # PII-masked
    Column("urgent", Boolean, nullable=False, default=False),
    Column("status", String(16), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

traces = Table(
    "traces", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session_id", String(32), nullable=True, index=True),
    Column("user_id", String(32), nullable=True),
    Column("turn_id", String(32), nullable=False, index=True),
    Column("seq", Integer, nullable=False),
    Column("type", String(16), nullable=False),  # agent|tool|llm|guard|memory|error
    Column("name", String(80), nullable=False),
    Column("detail", Text, nullable=True),       # PII-masked
    Column("status", String(16), nullable=False),
    Column("latency_ms", Float, nullable=True),
    Column("model", String(80), nullable=True),
    Column("tokens_in", Integer, nullable=True),
    Column("tokens_out", Integer, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

_engine = None


def get_engine():
    """One engine per process. NullPool suits serverless (no idle connections)."""
    global _engine
    if _engine is None:
        if DATABASE_URL.startswith("sqlite"):
            _engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

            @event.listens_for(_engine, "connect")
            def _pragma(conn, _):  # pragma: no cover - sqlite only
                conn.execute("PRAGMA journal_mode=WAL")
        else:
            _engine = create_engine(DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
        metadata.create_all(_engine)
    return _engine


def reset_engine() -> None:
    """Used by tests to simulate an app restart."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


def new_id(prefix: str = "", n: int = 8) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return prefix + "".join(secrets.choice(alphabet) for _ in range(n))


def now() -> datetime:
    return now_pkt()


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def loads(s: str | None, default=None):
    if not s:
        return {} if default is None else default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return {} if default is None else default
