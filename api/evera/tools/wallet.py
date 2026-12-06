"""Simulated Sahulat Wallet: balance, charge, refund. No real money moves."""
from __future__ import annotations

from sqlalchemy import insert, select, update

from ..core.db import get_engine, now, transactions, wallets


class WalletError(Exception):
    pass


def balance(user_id: str, conn=None) -> int:
    def _get(c):
        row = c.execute(select(wallets.c.balance).where(wallets.c.user_id == user_id)).first()
        return int(row[0]) if row else 0
    if conn is not None:
        return _get(conn)
    with get_engine().connect() as c:
        return _get(c)


def charge(conn, user_id: str, session_id: str | None, amount: int, description: str,
           reference: str | None, kind: str = "charge") -> int:
    """Take money from the wallet inside the caller's DB transaction. Returns new balance."""
    current = balance(user_id, conn)
    if amount <= 0:
        raise WalletError("Amount must be more than zero.")
    if amount > current:
        raise WalletError(f"Wallet balance is PKR {current:,}, not enough for PKR {amount:,}.")
    new = current - amount
    conn.execute(update(wallets).where(wallets.c.user_id == user_id).values(balance=new, updated_at=now()))
    conn.execute(insert(transactions).values(user_id=user_id, session_id=session_id, kind=kind,
                                             amount=amount, description=description,
                                             reference=reference, created_at=now()))
    return new


def refund(conn, user_id: str, session_id: str | None, amount: int, description: str,
           reference: str | None) -> int:
    current = balance(user_id, conn)
    new = current + max(amount, 0)
    conn.execute(update(wallets).where(wallets.c.user_id == user_id).values(balance=new, updated_at=now()))
    if amount > 0:
        conn.execute(insert(transactions).values(user_id=user_id, session_id=session_id, kind="refund",
                                                 amount=amount, description=description,
                                                 reference=reference, created_at=now()))
    return new


def history(user_id: str, limit: int = 20) -> list[dict]:
    with get_engine().connect() as conn:
        rows = conn.execute(select(transactions).where(transactions.c.user_id == user_id)
                            .order_by(transactions.c.id.desc()).limit(limit)).mappings().all()
    return [{"kind": r["kind"], "amount": r["amount"], "description": r["description"],
             "reference": r["reference"], "created_at": str(r["created_at"])} for r in rows]
