from fastapi.testclient import TestClient
from app.main import app
from app.schemas import Coordinate


def test_jwt_auth_and_ownership_isolation(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": 1500.0,
            "duration_s": 240.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        reg_a = client.post(
            "/api/auth/register",
            json={"email": "alice@wayora.test", "full_name": "Alice", "password": "Password123!"},
        )
        assert reg_a.status_code in (200, 409)
        login_a = client.post(
            "/api/auth/login",
            json={"email": "alice@wayora.test", "password": "Password123!"},
        ).json()
        headers_a = {"Authorization": f"Bearer {login_a['access_token']}"}

        reg_b = client.post(
            "/api/auth/register",
            json={"email": "bob@wayora.test", "full_name": "Bob", "password": "Password123!"},
        )
        assert reg_b.status_code in (200, 409)
        login_b = client.post(
            "/api/auth/login",
            json={"email": "bob@wayora.test", "password": "Password123!"},
        ).json()
        headers_b = {"Authorization": f"Bearer {login_b['access_token']}"}

        me_a = client.get("/api/auth/me", headers=headers_a)
        assert me_a.status_code == 200
        assert me_a.json()["email"] == "alice@wayora.test"

        bad_me = client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
        assert bad_me.status_code == 401

        trip = client.post(
            "/api/trips",
            headers=headers_a,
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Private Trip",
            },
        ).json()
        trip_id = trip["trip_id"]

        assert client.get(f"/api/trips/{trip_id}", headers=headers_a).status_code == 200
        assert client.get(f"/api/trips/{trip_id}", headers=headers_b).status_code == 403
        assert client.post(f"/api/trips/{trip_id}/complete", headers=headers_b).status_code == 403
        assert client.get(f"/api/trips/{trip_id}").status_code == 401
