"""Turn GPS coordinates into one of the 12 Data Pack areas.

The Data Pack has area names but no coordinates, so this file holds our own
approximate centre point for each area (data we created, allowed by the rules).
"""
from __future__ import annotations

import math

AREA_CENTRES = {
    "Clifton": (24.8138, 67.0300),
    "DHA": (24.8125, 67.0665),
    "FB Area": (24.9300, 67.0750),
    "Gulistan-e-Johar": (24.9150, 67.1350),
    "Gulshan-e-Iqbal": (24.9180, 67.0971),
    "Korangi": (24.8320, 67.1300),
    "Lyari": (24.8638, 66.9947),
    "Malir": (24.8930, 67.2050),
    "Nazimabad": (24.9100, 67.0300),
    "North Nazimabad": (24.9420, 67.0400),
    "PECHS": (24.8650, 67.0650),
    "Saddar": (24.8556, 67.0262),
}
MAX_DISTANCE_KM = 15.0  # further than this from every centre = outside service area


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def resolve(lat: float, lon: float) -> dict:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Coordinates are out of range.")
    dists = sorted((haversine_km((lat, lon), c), area) for area, c in AREA_CENTRES.items())
    km, area = dists[0]
    if km > MAX_DISTANCE_KM:
        return {"area": None, "nearest_area": area, "distance_km": round(km, 1), "in_service_area": False,
                "message": "You seem to be outside our Karachi service areas. Please choose an area manually."}
    return {"area": area, "nearest_area": area, "distance_km": round(km, 1), "in_service_area": True,
            "message": f"Nearest service area: {area}."}


def resolve_ip(headers) -> dict:
    """Fallback when GPS is blocked: Vercel adds the visitor's approximate location to every
    request (x-vercel-ip-latitude / -longitude / -city). No outside service is called."""
    try:
        lat = float(headers.get("x-vercel-ip-latitude", ""))
        lon = float(headers.get("x-vercel-ip-longitude", ""))
    except ValueError:
        return {"area": None, "in_service_area": False, "source": "ip",
                "message": "Couldn't detect your location. Please choose your area."}
    out = resolve(lat, lon)
    out["source"] = "ip"
    out["city"] = headers.get("x-vercel-ip-city") or None
    return out
