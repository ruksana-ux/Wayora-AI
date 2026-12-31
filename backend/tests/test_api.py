from fastapi.testclient import TestClient
from app.main import app
from app.schemas import Coordinate


def test_health():
    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["service"] == "Wayora AI"


def test_trip_lifecycle_and_events(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": 1500.0,
            "duration_s": 240.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        create_res = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "MG Road",
                "solo_mode": True,
                "locale": "en",
            },
        )
        assert create_res.status_code == 200
        trip = create_res.json()
        trip_id = trip["trip_id"]
        assert trip["status"] == "active"

        get_res = client.get(f"/api/trips/{trip_id}")
        assert get_res.status_code == 200
        assert get_res.json()["destination_label"] == "MG Road"

        complete_res = client.post(f"/api/trips/{trip_id}/complete")
        assert complete_res.status_code == 200
        assert complete_res.json()["status"] == "completed"

        events_res = client.get(f"/api/trips/{trip_id}/events")
        assert events_res.status_code == 200
        event_types = [e["event_type"] for e in events_res.json()]
        assert "trip_started" in event_types
        assert "trip_completed" in event_types


def test_contacts_crud_and_sos(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": 1200.0,
            "duration_s": 180.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        contact_res = client.post(
            "/api/contacts",
            json={
                "name": "Asha",
                "phone_e164": "+919876543219",
                "relationship": "Sister",
            },
        )
        assert contact_res.status_code in (200, 409)
        contacts = client.get("/api/contacts").json()
        asha = next(c for c in contacts if c["phone_e164"] == "+919876543219")

        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Station",
            },
        ).json()

        sos_res = client.post(
            f"/api/trips/{trip['trip_id']}/sos",
            json={"trip_id": trip["trip_id"], "reason": "Test SOS", "user_confirmed": True},
        )
        assert sos_res.status_code == 200
        assert sos_res.json()["accepted"] is True

        del_res = client.delete(f"/api/contacts/{asha['id']}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True


def test_police_endpoint_mocked(monkeypatch):
    async def fake_police(lat: float, lng: float, radius_m: int = 5000):
        return [{
            "name": "Cubbon Park Police Station",
            "lat": lat,
            "lng": lng,
            "distance_m": 420.0,
            "navigation_url": f"https://www.openstreetmap.org/directions?from={lat},{lng}&to={lat},{lng}",
            "phone": "112",
            "source": "OpenStreetMap",
            "verification": "Directory listing only — verify independently",
        }]

    monkeypatch.setattr("app.main.nearby_police", fake_police)
    with TestClient(app) as client:
        res = client.get("/api/places/police?lat=12.9716&lng=77.5946&country=IN")
        assert res.status_code == 200
        body = res.json()
        assert len(body["results"]) == 1
        assert body["dispatch_capability"] == "directory_lookup_only"
        assert body["emergency_numbers"]["unified_emergency"] == "112"

        em = client.get("/api/emergency/numbers?country=US")
        assert em.status_code == 200
        assert em.json()["police"] == "911"


def test_route_simulator_diversion_vs_scam(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, Coordinate(lat=12.9750, lng=77.6177), destination],
            "distance_m": 5100.0,
            "duration_s": 720.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9784, "lng": 77.6408},
                "destination_label": "Indiranagar",
                "solo_mode": True,
            },
        ).json()
        trip_id = trip["trip_id"]

        diversion = client.post(f"/api/trips/{trip_id}/simulate", json={"scenario": "traffic_diversion"}).json()
        assert diversion["final"]["persistent_deviation"] is False
        assert diversion["final"]["risk_level"] == "low"

        scam = client.post(f"/api/trips/{trip_id}/simulate", json={"scenario": "off_route_scam"}).json()
        assert scam["final"]["persistent_deviation"] is True
        assert scam["final"]["risk_level"] == "high"
        assert scam["final"]["type"] == "safety_alert"
        assert "copilot_guidance" in scam["final"]


def test_websocket_stream_and_copilot_endpoint(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, Coordinate(lat=12.9750, lng=77.6177), destination],
            "distance_m": 5100.0,
            "duration_s": 720.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9784, "lng": 77.6408},
                "destination_label": "Indiranagar",
                "solo_mode": True,
            },
        ).json()
        trip_id = trip["trip_id"]

        with client.websocket_connect(f"/ws/trips/{trip_id}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "ws_connected"
            assert hello["trip_id"] == trip_id

            client.post(f"/api/trips/{trip_id}/simulate", json={"scenario": "off_route_scam"})
            received = [ws.receive_json() for _ in range(6)]
            assert any(msg["type"] == "safety_alert" for msg in received)

        cop = client.post(
            "/api/copilot/guidance",
            json={
                "trip_id": trip_id,
                "question": "Why did I get an alert?",
                "risk_score": 80,
                "risk_level": "high",
                "deviation_m": 450.0,
                "reasons": ["Persistent deviation"],
            },
        )
        assert cop.status_code == 200
        assert cop.json()["decision_authority"] == "deterministic_rules_only"


def test_contact_invite_consent_and_trip_sharing(monkeypatch):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": 1800.0,
            "duration_s": 300.0,
        }

    monkeypatch.setattr("app.main.get_route", fake_route)

    with TestClient(app) as client:
        c_res = client.post(
            "/api/contacts",
            json={"name": "Meera", "phone_e164": "+919876543211", "relationship": "Friend"},
        )
        assert c_res.status_code == 200
        contact = c_res.json()
        assert contact["consent_status"] == "pending"
        token = contact["invite_token"]

        acc = client.post(f"/api/contacts/invite/{token}/respond", json={"action": "accept"})
        assert acc.status_code == 200
        assert acc.json()["consent_status"] == "accepted"

        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Koramangala",
            },
        ).json()
        trip_id = trip["trip_id"]

        denied = client.post(f"/api/trips/{trip_id}/share", json={"passenger_consent": False})
        assert denied.status_code == 400

        shared = client.post(f"/api/trips/{trip_id}/share", json={"passenger_consent": True, "expires_minutes": 60})
        assert shared.status_code == 200
        share_token = shared.json()["share_token"]

        view = client.get(f"/api/share/{share_token}")
        assert view.status_code == 200
        assert view.json()["destination_label"] == "Koramangala"

        revoked = client.post(f"/api/trips/{trip_id}/share/revoke")
        assert revoked.status_code == 200
        assert revoked.json()["active"] is False

        after_revoke = client.get(f"/api/share/{share_token}")
        assert after_revoke.status_code == 404

        det = client.post(f"/api/trips/{trip_id}/sos/deterrent", json={"trip_id": trip_id})
        assert det.status_code == 200
        assert det.json()["mode"] == "deterrent_call"

        sos = client.post(
            f"/api/trips/{trip_id}/sos",
            json={"trip_id": trip_id, "reason": "Tiered SOS test", "user_confirmed": True, "tier": "verified_dispatch"},
        )
        assert sos.status_code == 200
        assert sos.json()["verified_deliveries"] == 0

        client.delete(f"/api/contacts/{contact['id']}")



