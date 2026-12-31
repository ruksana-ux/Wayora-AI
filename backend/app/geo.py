from math import radians, sin, cos, asin, sqrt
from .schemas import Coordinate

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(a: Coordinate, b: Coordinate) -> float:
    lat1, lon1, lat2, lon2 = map(radians, [a.lat, a.lng, b.lat, b.lng])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(h))


def point_segment_distance_m(p: Coordinate, a: Coordinate, b: Coordinate) -> float:
    # Local equirectangular projection is sufficiently accurate for short route segments.
    lat0 = radians((p.lat + a.lat + b.lat) / 3)
    scale_x = EARTH_RADIUS_M * cos(lat0)
    scale_y = EARTH_RADIUS_M
    px, py = radians(p.lng) * scale_x, radians(p.lat) * scale_y
    ax, ay = radians(a.lng) * scale_x, radians(a.lat) * scale_y
    bx, by = radians(b.lng) * scale_x, radians(b.lat) * scale_y
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0.0 if denom == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return ((px - (ax + t * dx)) ** 2 + (py - (ay + t * dy)) ** 2) ** 0.5


def distance_to_route_m(point: Coordinate, route: list[Coordinate]) -> float:
    if not route:
        return float("inf")
    if len(route) == 1:
        return haversine_m(point, route[0])
    return min(point_segment_distance_m(point, route[i], route[i + 1]) for i in range(len(route) - 1))


def route_length_m(route: list[Coordinate]) -> float:
    if len(route) < 2:
        return 0.0
    return sum(haversine_m(route[i], route[i + 1]) for i in range(len(route) - 1))


def detour_ratio(actual_distance_m: float, planned_distance_m: float) -> float:
    if planned_distance_m <= 0:
        return 1.0
    return actual_distance_m / planned_distance_m
