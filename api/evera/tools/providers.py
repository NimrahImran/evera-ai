"""search_providers and check_availability tools."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from ..config import PKT, now_pkt
from ..core.catalog import availability, providers, services
from ..core.db import bookings, get_engine
from ..core.nlu import DAY_PARTS


def search_providers(service_id: str, area: str, limit: int = 3) -> list[dict]:
    """Providers of a service who cover an area. Verified first, then rating, then experience."""
    svc = services()[service_id]
    found = [p for p in providers().values() if p.service_id == service_id and area in p.areas]
    found.sort(key=lambda p: (not p.verified, -p.rating, -p.years))
    return [{
        "provider_id": p.provider_id, "name": p.name, "rating": p.rating, "years": p.years,
        "verified": p.verified, "service": svc.name, "price_min": svc.min_price, "price_max": svc.max_price,
    } for p in found[:limit]]


def booked_slots(provider_ids: list[str]) -> set[tuple[str, str, str]]:
    if not provider_ids:
        return set()
    with get_engine().connect() as conn:
        rows = conn.execute(select(bookings.c.provider_id, bookings.c.date, bookings.c.slot).where(
            bookings.c.provider_id.in_(provider_ids), bookings.c.status == "confirmed")).all()
    return {(r[0], r[1], r[2]) for r in rows}


def _is_future(d: str, slot: str, now: datetime) -> bool:
    start = datetime.fromisoformat(f"{d}T{slot}").replace(tzinfo=PKT)
    return start > now


def check_availability(provider_id: str, date: str | None = None, time: str | None = None,
                       day_part: str | None = None, limit: int = 4) -> list[dict]:
    """Free future slots for one provider, filtered by date / exact time / part of day."""
    now = now_pkt()
    taken = booked_slots([provider_id])
    wanted = {time} if time else set(DAY_PARTS.get(day_part or "", [])) or None
    out = []
    for d, slot in availability().get(provider_id, []):
        if date and d != date:
            continue
        if wanted and slot not in wanted:
            continue
        if (provider_id, d, slot) in taken or not _is_future(d, slot, now):
            continue
        out.append({"date": d, "slot": slot})
        if len(out) >= limit:
            break
    return out


def is_slot_free(provider_id: str, date: str, slot: str) -> bool:
    offered = (date, slot) in set(availability().get(provider_id, []))
    return offered and _is_future(date, slot, now_pkt()) and \
        (provider_id, date, slot) not in booked_slots([provider_id])
