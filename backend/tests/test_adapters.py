from fastapi.testclient import TestClient
from app.main import app
from app.ride_adapters import get_ride_adapter, list_supported_platforms
from app.schemas import Coordinate


def test_supported_platforms_not_faked():
    platforms = list_supported_platforms()
    names = {p["platform"] for p in platforms}
    assert {"uber", "ola", "namma_yatri", "international"} <= names
    assert all(p["partner_api_configured"] is False for p in platforms)


def test_adapter_normalization():
    namma = get_ride_adapter("namma_yatri").parse_official_payload({
        "booking_id": "NY-1001",
        "start_location": {"lat": 12.9716, "lon": 77.5946},
        "end_location": {"lat": 12.9784, "lon": 77.6408},
        "destination_label": "Indiranagar Metro",
    })
    assert namma.platform == "namma_yatri"
    assert namma.verified_partner_api is False
    assert namma.origin.lat == 12.9716


def test_platform_import_endpoint(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {"geometry": [origin, destination], "distance_m": 4200.0, "duration_s": 600.0}

    monkeypatch.setattr("app.main.get_route", fake_route)
    with TestClient(app) as client:
        res = client.post(
            "/api/platforms/ola/import",
            json={
                "crn": "OLA-9988",
                "pickup_latlng": {"lat": 12.9716, "lng": 77.5946},
                "drop_latlng": {"lat": 12.9784, "lng": 77.6408},
                "drop_address": "Indiranagar",
            },
        )
        assert res.status_code == 200
        assert res.json()["platform"] == "ola"
        assert res.json()["verified_partner_api"] is False
