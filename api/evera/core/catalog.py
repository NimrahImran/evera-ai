"""Read-only Sahulat Data Pack: services, providers, slots, policy text, old bookings.

Loaded once per server instance and kept in memory (the files are small).
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import lru_cache

from ..config import DATA_DIR

# The 12 Karachi areas used across the Data Pack.
AREAS = [
    "Clifton", "DHA", "FB Area", "Gulistan-e-Johar", "Gulshan-e-Iqbal", "Korangi",
    "Lyari", "Malir", "Nazimabad", "North Nazimabad", "PECHS", "Saddar",
]

# Booking agents only offer these categories; bills are paid by the Payment agent.
HOME_CATEGORIES = {"Home Services", "Education"}
HEALTH_CATEGORIES = {"Health"}
BILL_CATEGORIES = {"Bills & Top-ups"}


@dataclass(frozen=True)
class Service:
    service_id: str
    category: str
    name: str
    min_price: int
    max_price: int


@dataclass(frozen=True)
class Provider:
    provider_id: str
    name: str
    service_id: str
    category: str
    areas: tuple[str, ...]
    rating: float
    years: int
    verified: bool


@lru_cache(maxsize=1)
def services() -> dict[str, Service]:
    with open(DATA_DIR / "services.csv", newline="", encoding="utf-8") as f:
        return {
            r["service_id"]: Service(
                r["service_id"], r["category"], r["service_name"],
                int(r["min_price_pkr"]), int(r["max_price_pkr"]),
            )
            for r in csv.DictReader(f)
        }


@lru_cache(maxsize=1)
def providers() -> dict[str, Provider]:
    with open(DATA_DIR / "providers.json", encoding="utf-8") as f:
        rows = json.load(f)
    return {
        r["provider_id"]: Provider(
            r["provider_id"], r["provider_name"], r["service_id"], r["category"],
            tuple(a.strip() for a in r["areas_served"].split(";") if a.strip()),
            float(r["rating_avg"]), int(r["years_experience"]), bool(r["verified"]),
        )
        for r in rows
    }


@lru_cache(maxsize=1)
def availability() -> dict[str, list[tuple[str, str]]]:
    """provider_id -> sorted list of (date, slot) that the provider offers."""
    out: dict[str, list[tuple[str, str]]] = {}
    with open(DATA_DIR / "provider_availability.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["provider_id"], []).append((r["date"], r["slot"]))
    for v in out.values():
        v.sort()
    return out


@lru_cache(maxsize=1)
def booking_lookup() -> dict[str, dict]:
    with open(DATA_DIR / "bookings_lookup.json", encoding="utf-8") as f:
        return {r["booking_id"]: r for r in json.load(f)}


@lru_cache(maxsize=1)
def policy_text() -> str:
    return (DATA_DIR / "sahulat_policies_faq.md").read_text(encoding="utf-8")


def slot_dates() -> tuple[str, str]:
    """First and last date that has any provider slot (6-12 Dec 2026 in the pack)."""
    dates = [d for v in availability().values() for d, _ in v]
    return min(dates), max(dates)
