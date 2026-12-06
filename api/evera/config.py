"""Central settings for Evera.

Every value can be changed with an environment variable, so the same code runs
on a laptop (SQLite, no keys) and on Vercel (Neon Postgres + Groq + Gemini).
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:  # .env is optional; on Vercel the variables come from project settings
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent  # .../api
DATA_DIR = BASE_DIR / "data"

APP_NAME = "Evera"
TAGLINE = "One chat. Every service."

# Pakistan has no daylight saving, so a fixed UTC+5 offset is exact.
PKT = timezone(timedelta(hours=5), name="PKT")

# --- Database -------------------------------------------------------------
# Neon gives a URL like postgresql://user:pass@host/db?sslmode=require
_db_url = next((os.getenv(k, "").strip() for k in
                ("DATABASE_URL", "POSTGRES_URL", "STORAGE_URL", "DATABASE_URL_UNPOOLED") if os.getenv(k, "").strip()), "")
if _db_url.startswith("postgres://"):
    _db_url = "postgresql://" + _db_url[len("postgres://"):]
if _db_url.startswith("postgresql://"):
    _db_url = "postgresql+psycopg://" + _db_url[len("postgresql://"):]
ON_VERCEL = bool(os.getenv("VERCEL"))
# Without DATABASE_URL: a local SQLite file. On Vercel only /tmp is writable (and it is
# wiped often), so production must set DATABASE_URL to Neon for real persistence.
_local_db = "/tmp/evera.db" if ON_VERCEL else str(BASE_DIR.parent / "evera_local.db")
DATABASE_URL = _db_url or f"sqlite:///{_local_db}"

# --- Auth -----------------------------------------------------------------
AUTH_SECRET = os.getenv("AUTH_SECRET", "dev-only-secret-change-me")
TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "72"))
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()

# --- LLM providers --------------------------------------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_URL = os.getenv("GROQ_URL", "https://api.groq.com/openai/v1/chat/completions")
GEMINI_URL = os.getenv(
    "GEMINI_URL", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
)
# Order matters: the first model is tried first, then the next on failure.
GROQ_MODELS = [m.strip() for m in os.getenv(
    "GROQ_MODELS", "llama-3.3-70b-versatile,openai/gpt-oss-120b,llama-3.1-8b-instant"
).split(",") if m.strip()]
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS", "gemini-2.5-flash,gemini-2.5-flash-lite"
).split(",") if m.strip()]
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "8"))
LLM_TOTAL_BUDGET_SECONDS = float(os.getenv("LLM_TOTAL_BUDGET_SECONDS", "15"))  # whole chain, per call
LLM_ENABLED = os.getenv("LLM_ENABLED", "1") not in ("0", "false", "False")

# --- Business rules (guardrails) -----------------------------------------
SESSION_SPEND_LIMIT_PKR = int(os.getenv("SESSION_SPEND_LIMIT_PKR", "15000"))
STARTING_WALLET_PKR = int(os.getenv("STARTING_WALLET_PKR", "20000"))
LATE_CANCEL_FEE_HOME_PKR = 200          # from sahulat_policies_faq.md
FREE_CANCEL_HOURS = 2                   # from sahulat_policies_faq.md
PENDING_ACTION_TTL_MINUTES = 15

LOG_FILE = os.getenv("EVERA_LOG_FILE", "/tmp/evera.log" if ON_VERCEL else str(BASE_DIR.parent / "logs" / "evera.log"))


def now_pkt() -> datetime:
    """Current time in Karachi. EVERA_NOW (ISO) freezes the clock for tests/eval."""
    frozen = os.getenv("EVERA_NOW")
    if frozen:
        dt = datetime.fromisoformat(frozen)
        return dt if dt.tzinfo else dt.replace(tzinfo=PKT)
    return datetime.now(PKT)
