import httpx
from .config import settings
from .geo import haversine_m
from .schemas import Coordinate

EMERGENCY_DIRECTORY: dict[str, dict] = {
    "IN": {
        "country": "India",
        "unified_emergency": "112",
        "police": "100",
        "women_helpline": "1091",
        "ambulance": "108",
    },
    "US": {
        "country": "United States",
        "unified_emergency": "911",
        "police": "911",
        "ambulance": "911",
    },
    "GB": {
        "country": "United Kingdom",
        "unified_emergency": "999 / 112",
        "police": "999 / 112",
        "non_emergency_police": "101",
    },
    "ES": {
        "country": "Spain",
        "unified_emergency": "112",
        "police": "091",
        "ambulance": "061",
    },
    "FR": {
        "country": "France",
        "unified_emergency": "112",
        "police": "17",
        "ambulance": "15",
    },
}


def get_emergency_numbers(country_code: str = "IN") -> dict:
    code = (country_code or "IN").strip().upper()
    entry = EMERGENCY_DIRECTORY.get(code, {
        "country": code,
        "unified_emergency": "112 (international GSM standard) or local emergency number",
        "police": "Verify local emergency number",
    })
    return {
        "country_code": code,
        **entry,
        "dispatch_capability": "directory_lookup_only",
        "disclaimer": "Directory lookup only. Wayora AI does not automatically dispatch police; call official emergency numbers directly.",
    }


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
