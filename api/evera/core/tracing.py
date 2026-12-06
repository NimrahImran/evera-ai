"""Tracing and logging: every agent step, tool call and model call is recorded.

Each chat turn gets a Tracer. Steps are kept in memory for the API response
("Behind the scenes" panel) and saved to the `traces` table. A masked one-line
summary is also written to the Python log (stdout on Vercel, a file locally).
"""
from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager

from sqlalchemy import insert

from ..config import LOG_FILE
from .db import dumps, get_engine, new_id, now, traces
from .pii import mask


def _build_logger() -> logging.Logger:
    log = logging.getLogger("evera")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    log.addHandler(stream)
    try:  # read-only file systems (Vercel) skip the file and keep stdout
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError:
        pass
    log.propagate = False
    return log


logger = _build_logger()


class Tracer:
    def __init__(self, session_id: str | None, user_id: str | None):
        self.session_id = session_id
        self.user_id = user_id
        self.turn_id = new_id("T", 10)
        self.steps: list[dict] = []
        self.started = time.perf_counter()

    def add(self, type_: str, name: str, detail=None, *, status: str = "ok",
            latency_ms: float | None = None, model: str | None = None,
            tokens_in: int | None = None, tokens_out: int | None = None) -> dict:
        if not isinstance(detail, str) and detail is not None:
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        step = {
            "seq": len(self.steps) + 1, "type": type_, "name": name,
            "detail": mask(detail)[:1500] if detail else None, "status": status,
            "latency_ms": round(latency_ms, 1) if latency_ms is not None else None,
            "model": model, "tokens_in": tokens_in, "tokens_out": tokens_out,
        }
        self.steps.append(step)
        logger.info("turn=%s %s:%s status=%s %s%s", self.turn_id, type_, name, status,
                    f"{step['latency_ms']}ms " if step["latency_ms"] is not None else "",
                    (step["detail"] or "")[:200])
        return step

    @contextmanager
    def step(self, type_: str, name: str, detail=None):
        """Time a block of work: `with tracer.step('tool', 'search_providers', args) as s:`"""
        t0 = time.perf_counter()
        holder: dict = {"status": "ok", "result": None}
        try:
            yield holder
        except Exception as exc:
            holder["status"] = "error"
            holder["result"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            info = detail
            if holder.get("result") is not None:
                info = {"input": detail, "output": holder["result"]}
            self.add(type_, name, info, status=holder["status"],
                     latency_ms=(time.perf_counter() - t0) * 1000)

    def total_ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 1)

    def usage(self) -> dict:
        tin = sum(s["tokens_in"] or 0 for s in self.steps)
        tout = sum(s["tokens_out"] or 0 for s in self.steps)
        models = [s["model"] for s in self.steps if s["type"] == "llm" and s["status"] == "ok"]
        return {"tokens_in": tin, "tokens_out": tout, "llm_calls": len(models),
                "models_used": sorted(set(models)), "total_ms": self.total_ms()}

    def save(self) -> None:
        if not self.steps:
            return
        ts = now()
        rows = [{
            "session_id": self.session_id, "user_id": self.user_id, "turn_id": self.turn_id,
            "seq": s["seq"], "type": s["type"], "name": s["name"], "detail": s["detail"],
            "status": s["status"], "latency_ms": s["latency_ms"], "model": s["model"],
            "tokens_in": s["tokens_in"], "tokens_out": s["tokens_out"], "created_at": ts,
        } for s in self.steps]
        try:
            with get_engine().begin() as conn:
                conn.execute(insert(traces), rows)
        except Exception as exc:  # tracing must never break the chat
            logger.error("trace save failed: %s", mask(str(exc)))


def log_event(name: str, **fields) -> None:
    logger.info("%s %s", name, mask(dumps(fields)))
