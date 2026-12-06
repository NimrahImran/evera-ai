"""Shared pieces for all agents: the turn context, the reply object and memory."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import update

from ..core.db import chat_sessions, dumps, get_engine, now, users
from ..core.nlu import Parsed
from ..core.tracing import Tracer


@dataclass
class Reply:
    text: str
    agent: str
    cards: list[dict] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


@dataclass
class Context:
    """Everything an agent needs for one chat turn."""
    user: dict
    session_id: str
    message: str
    parsed: Parsed
    state: dict                 # session memory: area, language, draft, ...
    tracer: Tracer
    selection: dict | None = None

    @property
    def lang(self) -> str:
        return self.state.get("language") or self.parsed.language or "en"

    @property
    def area(self) -> str | None:
        return self.state.get("area") or self.user.get("area")

    def remember(self, **values) -> None:
        changed = {k: v for k, v in values.items() if self.state.get(k) != v}
        if changed:
            self.state.update(changed)
            self.tracer.add("memory", "session_state.update",
                            {k: (v if k != "draft" else "updated") for k, v in changed.items()})


def save_state(session_id: str, user_id: str, state: dict) -> None:
    with get_engine().begin() as conn:
        conn.execute(update(chat_sessions).where(chat_sessions.c.id == session_id)
                     .values(state=dumps(state), updated_at=now()))
        values = {}
        if state.get("area"):
            values["area"] = state["area"]
        if state.get("language"):
            values["language"] = state["language"]
        if values:
            conn.execute(update(users).where(users.c.id == user_id).values(**values))
