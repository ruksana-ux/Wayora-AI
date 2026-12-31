import math
from typing import Any

import httpx
from .config import settings
from .geo import haversine_m
from .schemas import Coordinate

INDIA_HELPLINES: list[dict[str, str]] = [
    {
        "number": "112",
        "name": "National Emergency Response Support System (ERSS)",
        "scope": "India",
        "notes": "Unified 24x7 emergency number for police, fire and ambulance.",
    },
    {
        "number": "181",
        "name": "Women's Helpline (National)",
        "scope": "India",
        "notes": "24x7 support for women in distress; connects to the Women Helpline / District Women Protection Officer.",
    },
    {
        "number": "1091",
        "name": "Women Helpline (Bengaluru / Karnataka)",
        "scope": "India / Bengaluru",
        "notes": "24x7 women's helpline support in Bengaluru/Karnataka.",
    },
]

EMERGENCY_DIRECTORY: dict[str, dict] = {
    "IN": {
        "country": "India",
        "unified_emergency": "112",
        "police": "100",
        "women_helpline": "181",
        "women_helpline_1091": "1091",
        "ambulance": "108",
        "cyber_fraud": "1930",
        "helplines": INDIA_HELPLINES,
    },
    "US": {
        "country": "United States",
        "unified_emergency": "911",
        "police": "911",
        "ambulance": "911",
        "helplines": [
            {"number": "911", "name": "Emergency services", "scope": "US", "notes": "Police, fire and ambulance."}
        ],
    },
    "GB": {
        "country": "United Kingdom",
        "unified_emergency": "999 / 112",
        "police": "999 / 112",
        "non_emergency_police": "101",
        "helplines": [
            {"number": "999", "name": "Emergency services", "scope": "UK", "notes": "Police, fire and ambulance; 112 also works."},
            {"number": "101", "name": "Police non-emergency", "scope": "UK", "notes": "Non-urgent police matters."},
        ],
    },
    "ES": {
        "country": "Spain",
        "unified_emergency": "112",
        "police": "091",
        "ambulance": "061",
        "helplines": [
            {"number": "112", "name": "Emergency services", "scope": "Spain", "notes": "Unified emergency number."}
        ],
    },
    "FR": {
        "country": "France",
        "unified_emergency": "112",
        "police": "17",
        "ambulance": "15",
        "helplines": [
            {"number": "112", "name": "Emergency services", "scope": "France / EU", "notes": "Unified emergency number."}
        ],
    },
}

SAFE_HAVEN_CATEGORIES: dict[str, dict[str, Any]] = {
    "hospital": {"label": "24x7 Hospital", "unverified_label": "Hospital (24x7 unverified)", "verified_priority": 1},
    "police": {"label": "Police Station / Outpost", "unverified_label": "Police Station / Outpost", "verified_priority": 2},
    "fuel": {"label": "24x7 Fuel Station", "unverified_label": "Fuel Station (24x7 unverified)", "verified_priority": 3},
}

_COMPASS_POINTS = (
    "North",
    "North-East",
    "East",
    "South-East",
    "South",
    "South-West",
    "West",
    "North-West",
)


def get_emergency_numbers(country_code: str = "IN") -> dict:
    code = (country_code or "IN").strip().upper()
    entry = EMERGENCY_DIRECTORY.get(code, {
        "country": code,
        "unified_emergency": "112 (international GSM standard) or local emergency number",
        "police": "Verify local emergency number",
        "helplines": [],
    })
    return {
        "country_code": code,
        **entry,
        "dispatch_capability": "directory_lookup_only",
        "disclaimer": "Directory lookup only. Wayora AI does not automatically dispatch police; call official emergency numbers directly.",
    }


def _compass_direction(bearing_deg: float) -> str:
    index = int(round((bearing_deg % 360.0) / 45.0)) % len(_COMPASS_POINTS)
    return _COMPASS_POINTS[index]


def _bearing_deg(origin_lat: float, origin_lng: float, target_lat: float, target_lng: float) -> float:
    lat1 = math.radians(origin_lat)
    lat2 = math.radians(target_lat)
    delta_lng = math.radians(target_lng - origin_lng)
    y = math.sin(delta_lng) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta_lng)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _is_tagged_24x7(tags: dict[str, Any]) -> bool:
    hours = str(tags.get("opening_hours") or "").lower().replace(" ", "")
    if not hours:
        return False
    return any(
        marker in hours
        for marker in ("24/7", "24-7", "00:00-24:00", "00:00-23:59", "mo-su00:00-24:00")
    )


def _safe_haven_24x7_status(category: str, tags: dict[str, Any]) -> tuple[bool, str]:
    tagged = _is_tagged_24x7(tags)
    opening_hours = str(tags.get("opening_hours") or "").strip()
    if category == "hospital":
        emergency = str(tags.get("emergency") or "").lower() in ("yes", "true", "1")
        speciality = str(tags.get("healthcare:speciality") or "").lower()
        if tagged:
            return True, "OpenStreetMap opening_hours=24/7"
        if emergency or "emergency" in speciality:
            return True, "Emergency department tagged on OpenStreetMap"
        return False, "24x7 status not tagged — verify before relying on it"
    if category == "police":
        if tagged:
            return True, "OpenStreetMap opening_hours=24/7"
        if not opening_hours:
            return True, "Police station/outpost assumed staffed 24x7 — verify locally"
        return False, f"Listed opening_hours '{opening_hours}' — verify 24x7 availability"
    if tagged:
        return True, "OpenStreetMap opening_hours=24/7"
    return False, "24x7 status not tagged — verify before relying on it"


def _format_address(tags: dict[str, Any]) -> str | None:
    full = tags.get("addr:full")
    if full:
        return str(full)
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
        tags.get("addr:city"),
        tags.get("addr:postcode"),
    ]
    text = ", ".join(str(part).strip() for part in parts if part and str(part).strip())
    return text or None


def _categorize_safe_haven(tags: dict[str, Any]) -> str | None:
    amenity = str(tags.get("amenity") or "").lower()
    if amenity == "hospital":
        return "hospital"
    if amenity == "police":
        return "police"
    if amenity == "fuel":
        return "fuel"
    return None


async def nearby_police(lat: float, lng: float, radius_m: int = 5000) -> list[dict]:
    # OpenStreetMap data is community-maintained and may be incomplete/outdated.
    query = (
        f'[out:json];(node["amenity"="police"](around:{radius_m},{lat},{lng});'
        f'way["amenity"="police"](around:{radius_m},{lat},{lng}););out center tags;'
    )
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "WayoraAI/0.1 (safety prototype)"}) as client:
        r = await client.post(settings.overpass_url, data={"data": query})
        r.raise_for_status()
        elements = r.json().get("elements", [])

    origin = Coordinate(lat=lat, lng=lng)
    results = []
    for item in elements[:30]:
        tags = item.get("tags", {})
        center = item.get("center", item)
        s_lat, s_lng = center.get("lat"), center.get("lon")
        dist_m = None
        nav_url = None
        if s_lat is not None and s_lng is not None:
            dist_m = round(haversine_m(origin, Coordinate(lat=s_lat, lng=s_lng)), 1)
            nav_url = f"https://www.openstreetmap.org/directions?from={lat},{lng}&to={s_lat},{s_lng}"
        results.append(
            {
                "name": tags.get("name", "Police station (unverified listing)"),
                "lat": s_lat,
                "lng": s_lng,
                "distance_m": dist_m,
                "navigation_url": nav_url,
                "phone": tags.get("phone"),
                "source": "OpenStreetMap",
                "verification": "Directory listing only — verify phone/location independently; not direct police dispatch",
            }
        )
    results.sort(key=lambda x: x["distance_m"] if x["distance_m"] is not None else float("inf"))
    return results


async def nearby_safe_havens(
    lat: float,
    lng: float,
    radius_m: int = 5000,
    *,
    limit: int = 30,
) -> list[dict]:
    """Find and prioritise 24x7 safe havens (hospitals, police, fuel stations).

    The OpenStreetMap/Overpass directory is community-maintained and can be
    incomplete or stale. Verified 24x7 listings are ranked first, then by
    category priority (hospital, police, fuel) and distance. Each result
    includes a distance, compass direction, and Google Maps navigation link.
    """
    query = (
        f"[out:json][timeout:20];("
        f'node["amenity"="hospital"](around:{radius_m},{lat},{lng});'
        f'way["amenity"="hospital"](around:{radius_m},{lat},{lng});'
        f'node["amenity"="police"](around:{radius_m},{lat},{lng});'
        f'way["amenity"="police"](around:{radius_m},{lat},{lng});'
        f'node["amenity"="fuel"](around:{radius_m},{lat},{lng});'
        f'way["amenity"="fuel"](around:{radius_m},{lat},{lng});'
        f");out center tags;"
    )
    async with httpx.AsyncClient(
        timeout=20, headers={"User-Agent": "WayoraAI/0.1 (safety prototype)"}
    ) as client:
        response = await client.post(settings.overpass_url, data={"data": query})
        response.raise_for_status()
        elements = response.json().get("elements", [])

    origin = Coordinate(lat=lat, lng=lng)
    results: list[dict[str, Any]] = []
    for item in elements:
        tags = item.get("tags") or {}
        category = _categorize_safe_haven(tags)
        if not category:
            continue
        center = item.get("center", item)
        s_lat, s_lng = center.get("lat"), center.get("lon")
        if s_lat is None or s_lng is None:
            continue
        try:
            target = Coordinate(lat=float(s_lat), lng=float(s_lng))
        except (TypeError, ValueError):
            continue
        dist_m = round(haversine_m(origin, target), 1)
        bearing = _bearing_deg(lat, lng, target.lat, target.lng)
        direction = _compass_direction(bearing)
        is_24x7, verification = _safe_haven_24x7_status(category, tags)
        category_meta = SAFE_HAVEN_CATEGORIES[category]
        category_label = (
            category_meta["label"] if is_24x7 else category_meta["unverified_label"]
        )
        if category == "police":
            subtype = str(tags.get("police") or "").lower()
            if subtype == "outpost":
                category_label = "Police Outpost"
            else:
                category_label = category_meta["label"]
        priority = int(category_meta["verified_priority"]) + (0 if is_24x7 else 10)
        maps_nav_url = (
            f"https://www.google.com/maps/dir/?api=1&destination={target.lat:.6f},{target.lng:.6f}"
            "&travelmode=driving"
        )
        results.append(
            {
                "name": tags.get("name")
                or f"{category_label} (unverified listing)",
                "category": category,
                "category_label": category_label,
                "is_safe_haven": True,
                "is_24x7": is_24x7,
                "is_24x7_verified": is_24x7,
                "verification_status": verification,
                "priority": priority,
                "lat": target.lat,
                "lng": target.lng,
                "distance_m": dist_m,
                "distance_km": round(dist_m / 1000.0, 2),
                "bearing_deg": round(bearing, 1),
                "direction": direction,
                "direction_label": direction,
                "phone": tags.get("phone") or tags.get("contact:phone"),
                "opening_hours": tags.get("opening_hours"),
                "address": _format_address(tags),
                "google_maps_navigation_url": maps_nav_url,
                "navigation_url": maps_nav_url,
                "google_maps_url": (
                    f"https://www.google.com/maps/search/?api=1&query={target.lat:.6f},{target.lng:.6f}"
                ),
                "source": "OpenStreetMap",
                "verification_note": (
                    f"{verification}. OpenStreetMap listings are community-maintained and may be "
                    "incomplete or stale — verify the location/phone independently and call 112 "
                    "directly in an emergency. This is a directory lookup, not dispatch."
                ),
            }
        )

    results.sort(
        key=lambda item: (
            item["priority"],
            item["distance_m"] if item["distance_m"] is not None else float("inf"),
        )
    )
    return results[: max(1, int(limit))]
