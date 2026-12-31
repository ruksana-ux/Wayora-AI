from datetime import datetime, timedelta, timezone
from typing import Literal
import httpx
from .config import settings
from .schemas import Coordinate


async def get_route(origin: Coordinate, destination: Coordinate) -> dict:
    # Public OSRM demo server: development only, no production SLA or traffic data.
    url = (
        f"{settings.osrm_base_url}/route/v1/driving/"
        f"{origin.lng},{origin.lat};{destination.lng},{destination.lat}"
    )
    params = {"overview": "full", "geometries": "geojson", "steps": "false"}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise ValueError("No route was returned by the routing provider")
    route = payload["routes"][0]
    coords = [Coordinate(lat=lat, lng=lng) for lng, lat in route["geometry"]["coordinates"]]
    return {"geometry": coords, "distance_m": route["distance"], "duration_s": route["duration"]}


def sample_route_points(route: list[Coordinate], count: int = 6) -> list[Coordinate]:
    if not route:
        return []
    if len(route) == 1:
        return [route[0]] * count
    if len(route) < count:
        # Linearly interpolate along segments so short/mocked routes still produce `count` points.
        pts: list[Coordinate] = []
        total_segments = len(route) - 1
        for i in range(count):
            pos = (i / (count - 1)) * total_segments
            seg = min(int(pos), total_segments - 1)
            frac = pos - seg
            a, b = route[seg], route[seg + 1]
            pts.append(
                Coordinate(
                    lat=a.lat + (b.lat - a.lat) * frac,
                    lng=a.lng + (b.lng - a.lng) * frac,
                )
            )
        return pts
    step = (len(route) - 1) / (count - 1)
    return [route[round(i * step)] for i in range(count)]


def generate_simulation_points(
    route: list[Coordinate],
    scenario: Literal["normal", "traffic_diversion", "off_route_scam", "long_stop"],
) -> list[dict]:
    """Generate deterministic GPS telemetry points for testing route-monitoring scenarios."""
    pts = sample_route_points(route, 6)
    if not pts:
        return []
    base_time = datetime.now(timezone.utc)
    sim: list[dict] = []

    for idx, pt in enumerate(pts):
        lat, lng = pt.lat, pt.lng
        speed = 9.5
        ts = base_time + timedelta(seconds=idx * 20)

        if scenario == "traffic_diversion":
            # Brief 1-point ~165m diversion (0.0015 deg) that rejoins the route, below persistence threshold.
            if idx == 2:
                lat += 0.0015
        elif scenario == "off_route_scam":
            # Persistent >450m off-route deviation (0.0045 deg) across 4 consecutive points.
            if idx >= 2:
                lat += 0.0045
                lng += 0.0030
        elif scenario == "long_stop":
            if idx >= 2:
                lat, lng = pts[1].lat, pts[1].lng
                speed = 0.0
                ts = base_time + timedelta(seconds=20 + (idx - 1) * 70)

        sim.append(
            {
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "speed_mps": speed,
                "accuracy_m": 8.0,
                "heading": 90.0,
                "recorded_at": ts,
            }
        )
    return sim
