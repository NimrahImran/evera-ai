"""Sign up, log in and guest accounts.

Passwords are stored as salted PBKDF2 hashes (never plain text).
Tokens are signed with HMAC-SHA256, so nobody can fake another user's token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from sqlalchemy import insert, select

import httpx

from ..config import AUTH_SECRET, GOOGLE_CLIENT_ID, STARTING_WALLET_PKR, TOKEN_TTL_HOURS
from .db import get_engine, new_id, now, users, wallets

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_ITERATIONS = 120_000


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, iters, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def make_token(user_id: str) -> str:
    payload = _b64(json.dumps({"uid": user_id, "exp": int(time.time()) + TOKEN_TTL_HOURS * 3600}).encode())
    sig = _b64(hmac.new(AUTH_SECRET.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(token: str) -> str | None:
    """Return the user id inside a valid, unexpired token, else None."""
    try:
        payload, sig = token.split(".")
        good = _b64(hmac.new(AUTH_SECRET.encode(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(_unb64(payload))
        if int(data.get("exp", 0)) < time.time():
            return None
        return str(data["uid"])
    except (ValueError, KeyError, TypeError):
        return None


def _create_user(conn, *, email, name, password_hash, is_guest) -> dict:
    uid = new_id("U", 12)
    ts = now()
    conn.execute(insert(users).values(
        id=uid, email=email, name=name, password_hash=password_hash, is_guest=is_guest,
        area=None, language=None, created_at=ts,
    ))
    conn.execute(insert(wallets).values(user_id=uid, balance=STARTING_WALLET_PKR, updated_at=ts))
    return {"id": uid, "email": email, "name": name, "is_guest": is_guest, "area": None}


def signup(email: str, name: str, password: str) -> dict:
    email = (email or "").strip().lower()
    name = (name or "").strip()
    if not EMAIL_RE.match(email):
        raise AuthError("Please enter a valid email address.")
    if len(name) < 2 or len(name) > 60:
        raise AuthError("Name should be 2 to 60 characters.")
    if len(password or "") < 8:
        raise AuthError("Password should be at least 8 characters.")
    with get_engine().begin() as conn:
        if conn.execute(select(users.c.id).where(users.c.email == email)).first():
            raise AuthError("An account with this email already exists. Please log in.", 409)
        user = _create_user(conn, email=email, name=name,
                            password_hash=hash_password(password), is_guest=False)
    return user


def login(email: str, password: str) -> dict:
    email = (email or "").strip().lower()
    with get_engine().connect() as conn:
        row = conn.execute(select(users).where(users.c.email == email)).mappings().first()
    if not row or not verify_password(password or "", row["password_hash"]):
        raise AuthError("Email or password is incorrect.", 401)
    return public_user(row)


def create_guest() -> dict:
    with get_engine().begin() as conn:
        return _create_user(conn, email=None, name="Guest", password_hash=None, is_guest=True)


def get_user(user_id: str) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(select(users).where(users.c.id == user_id)).mappings().first()
    return public_user(row) if row else None


def public_user(row) -> dict:
    return {
        "id": row["id"], "email": row["email"], "name": row["name"],
        "is_guest": bool(row["is_guest"]), "area": row["area"], "language": row["language"],
    }


def google_login(credential: str) -> dict:
    """Verify a Google ID token with Google, then log in or create the matching user."""
    if not GOOGLE_CLIENT_ID:
        raise AuthError("Google sign-in is not set up yet.", 503)
    try:
        r = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential}, timeout=8)
        info = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        raise AuthError("Couldn't reach Google. Try again.", 502) from None
    if info.get("aud") != GOOGLE_CLIENT_ID or info.get("iss") not in ("accounts.google.com", "https://accounts.google.com") \
            or str(info.get("email_verified")).lower() != "true" or not info.get("email"):
        raise AuthError("Google sign-in failed. Try again.", 401)
    email = info["email"].strip().lower()
    name = (info.get("name") or email.split("@")[0])[:60]
    with get_engine().begin() as conn:
        row = conn.execute(select(users).where(users.c.email == email)).mappings().first()
        if row:
            return public_user(row)
        return _create_user(conn, email=email, name=name, password_hash=None, is_guest=False)
