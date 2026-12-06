"""Booking tools: create, cancel, look up, list. Called only after the user confirms."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from ..config import FREE_CANCEL_HOURS, LATE_CANCEL_FEE_HOME_PKR, PKT, now_pkt
from ..core.catalog import booking_lookup, providers, services
from ..core.db import bookings, get_engine, new_id, now
from . import providers as provider_tools
from . import wallet


class BookingError(Exception):
    def __init__(self, message: str, code: str = "booking_error"):
        super().__init__(message)
        self.message = message
        self.code = code


def create_booking(user_id: str, session_id: str, provider_id: str, date: str, slot: str,
                   area: str) -> dict:
    """Create the booking and charge the wallet in ONE database transaction."""
    prov = providers().get(provider_id)
    if not prov:
        raise BookingError("Provider not found.", "not_found")
    svc = services()[prov.service_id]
    if area not in prov.areas:
        raise BookingError(f"{prov.name} does not serve {area}.", "area_mismatch")
    if not provider_tools.is_slot_free(provider_id, date, slot):
        raise BookingError("This slot is no longer available.", "slot_taken")
    booking_id = new_id("EV", 6)
    amount = svc.min_price  # visit charge; provider confirms the final quote (policy: Pricing)
    try:
        with get_engine().begin() as conn:
            conn.execute(insert(bookings).values(
                id=booking_id, user_id=user_id, session_id=session_id, service_id=svc.service_id,
                service_name=svc.name, category=svc.category, provider_id=provider_id,
                provider_name=prov.name, area=area, date=date, slot=slot, amount=amount,
                status="confirmed", refund_amount=None, created_at=now(), cancelled_at=None))
            new_balance = wallet.charge(conn, user_id, session_id, amount,
                                        f"{svc.name} with {prov.name}", booking_id)
    except IntegrityError as exc:  # someone booked the same slot a moment ago
        raise BookingError("This slot was just booked by someone else.", "slot_taken") from exc
    except wallet.WalletError as exc:
        raise BookingError(str(exc), "insufficient_balance") from exc
    return {"booking_id": booking_id, "service": svc.name, "category": svc.category,
            "provider": prov.name, "provider_id": provider_id, "area": area, "date": date,
            "slot": slot, "amount": amount, "price_max": svc.max_price, "status": "confirmed",
            "wallet_balance": new_balance}


def get_own_booking(user_id: str, booking_id: str) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(select(bookings).where(bookings.c.id == booking_id,
                                                  bookings.c.user_id == user_id)).mappings().first()
    return _public(row) if row else None


def cancellation_quote(booking: dict) -> dict:
    """Refund amount by policy: free up to 2h before the slot, else PKR 200 fee for home services."""
    start = datetime.fromisoformat(f"{booking['date']}T{booking['slot']}").replace(tzinfo=PKT)
    hours_left = (start - now_pkt()).total_seconds() / 3600
    fee = 0
    if hours_left < FREE_CANCEL_HOURS and booking["category"] == "Home Services":
        fee = LATE_CANCEL_FEE_HOME_PKR
    return {"hours_left": round(hours_left, 1), "fee": fee,
            "refund": max(booking["amount"] - fee, 0), "started": hours_left <= 0}


def cancel_booking(user_id: str, session_id: str, booking_id: str) -> dict:
    booking = get_own_booking(user_id, booking_id)
    if not booking:
        raise BookingError("Booking not found in your account.", "not_found")
    if booking["status"] != "confirmed":
        raise BookingError("This booking is already cancelled.", "already_cancelled")
    quote = cancellation_quote(booking)
    if quote["started"]:
        raise BookingError("This booking's time has already passed, so it cannot be cancelled here.",
                           "too_late")
    with get_engine().begin() as conn:
        result = conn.execute(update(bookings).where(
            bookings.c.id == booking_id, bookings.c.status == "confirmed").values(
            status="cancelled", refund_amount=quote["refund"], cancelled_at=now()))
        if result.rowcount != 1:
            raise BookingError("This booking is already cancelled.", "already_cancelled")
        new_balance = wallet.refund(conn, user_id, session_id, quote["refund"],
                                    f"Refund for {booking['service']} ({booking_id})", booking_id)
    return {**booking, "status": "cancelled", "refund": quote["refund"], "fee": quote["fee"],
            "wallet_balance": new_balance}


def list_bookings(user_id: str, limit: int = 20) -> list[dict]:
    with get_engine().connect() as conn:
        rows = conn.execute(select(bookings).where(bookings.c.user_id == user_id)
                            .order_by(bookings.c.created_at.desc()).limit(limit)).mappings().all()
    return [_public(r) for r in rows]


def lookup_historic(booking_id: str) -> dict | None:
    """Old Sahulat bookings from bookings_lookup.xlsx (status + refund eligibility)."""
    r = booking_lookup().get(booking_id)
    if not r:
        return None
    return {"booking_id": r["booking_id"], "service": r["service_name"], "area": r["area"],
            "status": r["status"], "scheduled_for": r["scheduled_for"],
            "amount": int(r["quoted_price_pkr"]), "refund_eligible": r["refund_eligible"] == "Yes",
            "channel": r["channel"]}


def _public(row) -> dict:
    return {"booking_id": row["id"], "service": row["service_name"], "category": row["category"],
            "provider": row["provider_name"], "provider_id": row["provider_id"], "area": row["area"],
            "date": row["date"], "slot": row["slot"], "amount": row["amount"], "status": row["status"],
            "refund_amount": row["refund_amount"], "created_at": str(row["created_at"])}


def slot_label(date: str, slot: str) -> str:
    d = datetime.fromisoformat(date)
    hour = int(slot[:2])
    ampm = "AM" if hour < 12 else "PM"
    h12 = hour if 1 <= hour <= 12 else (hour - 12 if hour > 12 else 12)
    return f"{d.strftime('%a %d %b')}, {h12}:00 {ampm}"


