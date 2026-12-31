from app.geo import detour_ratio, haversine_m, route_length_m
from app.risk import assess_point
from app.routing import generate_simulation_points
from app.schemas import Coordinate


def test_normal_on_route_low_risk():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]
    res = assess_point(route[0], route, speed_mps=10.0, stopped_seconds=0, deviation_m=15.0, solo_mode=False)
    assert res["risk_level"] == "low"
    assert res["risk_score"] == 0


def test_brief_traffic_diversion_not_persistent():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]
    res = assess_point(
        route[0],
        route,
        speed_mps=8.0,
        stopped_seconds=0,
        deviation_m=160.0,
        solo_mode=False,
        consecutive_deviations=1,
    )
    assert res["risk_level"] == "medium"
    assert res["persistent_deviation"] is False


def test_persistent_off_route_scam_high_risk():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]
    res = assess_point(
        route[0],
        route,
        speed_mps=9.0,
        stopped_seconds=0,
        deviation_m=450.0,
        solo_mode=True,
        consecutive_deviations=3,
    )
    assert res["risk_level"] == "high"
    assert res["persistent_deviation"] is True
    assert res["risk_score"] >= 65


def test_long_route_detour_ratio_detected():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]
    planned = route_length_m(route)
    assert planned > 4000
    assert detour_ratio(planned * 1.6, planned) > 1.4
    res = assess_point(
        route[0],
        route,
        speed_mps=9.0,
        stopped_seconds=0,
        deviation_m=150.0,
        solo_mode=False,
        consecutive_deviations=1,
        actual_distance_m=planned * 1.6,
        planned_distance_m=planned,
    )
    assert res["risk_score"] >= 55
    assert any("detour" in r.lower() for r in res["reasons"])


def test_simulation_points_scenarios():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]
    normal = generate_simulation_points(route, "normal")
    scam = generate_simulation_points(route, "off_route_scam")
    assert len(normal) > 0
    assert len(scam) == len(normal)
    assert haversine_m(Coordinate(**normal[-1]), Coordinate(**scam[-1])) > 300
