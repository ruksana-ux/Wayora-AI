import asyncio
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.fare_audit import (
    DETOUR_INFLATION_THRESHOLD_PCT,
    build_fare_audit_receipt,
    classify_route_detour,
    compute_tariff_fare,
    get_tariff_card,
    verify_receipt_integrity,
)
from app.main import app
from app.places import (
    _compass_direction,
    _safe_haven_24x7_status,
    get_emergency_numbers,
    nearby_safe_havens,
)
from app.rag import get_advisory_by_id
from app.schemas import Coordinate


def _fake_route(distance_m: float = 5100.0, duration_s: float = 720.0):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, Coordinate(lat=12.9750, lng=77.6177), destination],
            "distance_m": distance_m,
            "duration_s": duration_s,
        }

    return fake_route


def test_tariff_grounding_and_exact_overcharge_math():
    auto = get_tariff_card("auto")
    assert auto["base_fare_inr"] == 36.0
    assert auto["base_distance_m"] == 2000.0
    assert auto["per_km_inr"] == 18.0
    assert auto["night_multiplier"] == 1.5

    cab = get_tariff_card("cab")
    assert (cab["base_fare_inr"], cab["base_distance_m"], cab["per_km_inr"]) == (100.0, 4000.0, 24.0)
    premium = get_tariff_card("cab_premium")
    assert (premium["base_fare_inr"], premium["base_distance_m"], premium["per_km_inr"]) == (
        115.0,
        4000.0,
        28.0,
    )

    # Tariff cards are grounded in the local RAG advisory JSON.
    auto_doc = get_advisory_by_id("ka-bengaluru-auto-fare-card")
    assert auto_doc is not None
    auto_rules = " ".join(auto_doc["rules"])
    assert "₹36" in auto_rules and "₹18" in auto_rules and "1.5" in auto_rules
    assert "10:00 PM" in auto_rules and "5:00 AM" in auto_rules
    cab_doc = get_advisory_by_id("ka-bengaluru-cab-fare-card")
    assert cab_doc is not None
    cab_rules = " ".join(cab_doc["rules"])
    assert "₹100" in cab_rules and "₹24" in cab_rules and "₹115" in cab_rules and "₹28" in cab_rules
    assert "waiting" in (cab_doc["content"] + " ".join(cab_doc["rules"])).lower()

    # 5 km auto: ₹36 first 2 km + 3 km × ₹18 = ₹90.
    day = compute_tariff_fare(auto, 5000.0, hour_ist=12)
    assert day["distance_charge_inr"] == 54.0
    assert day["meter_fare_inr"] == 90.0
    assert day["night_surcharge_inr"] == 0.0
    assert day["total_inr"] == 90.0

    # Night window 10 PM-5 AM applies exactly 1.5x.
    night = compute_tariff_fare(auto, 5000.0, hour_ist=23)
    assert night["night_window_active"] is True
    assert night["night_multiplier"] == 1.5
    assert night["night_surcharge_inr"] == 45.0
    assert night["total_inr"] == 135.0
    assert compute_tariff_fare(auto, 5000.0, hour_ist=22)["total_inr"] == 135.0
    assert compute_tariff_fare(auto, 5000.0, hour_ist=5)["total_inr"] == 90.0
    assert compute_tariff_fare(auto, 5000.0, hour_ist=4)["total_inr"] == 135.0

    # Waiting charges: auto reference ₹1/min after 0 free; cab ₹2/min after 5 free.
    auto_waiting = compute_tariff_fare(auto, 5000.0, hour_ist=12, waiting_minutes=10)
    assert auto_waiting["waiting_charge_inr"] == 10.0
    assert auto_waiting["total_inr"] == 100.0
    cab_waiting = compute_tariff_fare(cab, 4000.0, hour_ist=12, waiting_minutes=15)
    assert cab_waiting["billable_waiting_minutes"] == 10.0
    assert cab_waiting["waiting_charge_inr"] == 20.0
    assert cab_waiting["total_inr"] == 120.0

    # Exact overcharge: planned 5 km day auto = ₹90; actual 6.8 km = ₹36 + 4.8×18 = ₹122.40.
    receipt = build_fare_audit_receipt(
        trip_id="fare-math-1",
        planned_distance_m=5000.0,
        planned_duration_s=600.0,
        vehicle_type="auto",
        actual_distance_m=6800.0,
        actual_duration_s=640.0,
        hour_ist=12,
        generated_at=datetime(2026, 12, 31, 6, 0, tzinfo=timezone.utc),
    )
    assert receipt["receipt_type"] == "Trip Fare & Route Audit Receipt"
    assert receipt["fare_breakdown"]["expected_fare_inr"] == 90.0
    assert receipt["fare_breakdown"]["actual_route_tariff_inr"] == 122.4
    assert receipt["fare_breakdown"]["actual_fare_inr"] == 122.4
    assert receipt["fare_breakdown"]["overcharge_inr"] == 32.4
    assert receipt["route_audit"]["classification"] == "commercial_fare_padding_detour"
    assert receipt["verdict"]["is_potential_overcharge"] is True
    assert receipt["verdict"]["label"] == "Potential Overcharge: +₹32.40"
    assert receipt["tariff"]["advisory_id"] == "ka-bengaluru-auto-fare-card"
    assert receipt["tariff"]["grounding"]["citations"][0]["id"] == "ka-bengaluru-auto-fare-card"
    assert receipt["integrity"]["tamper_evident"] is True
    assert verify_receipt_integrity(receipt) is True

    tampered = {**receipt, "fare_breakdown": {**receipt["fare_breakdown"], "overcharge_inr": 0.0}}
    assert verify_receipt_integrity(tampered) is False

    # Reported fare above expected on a short route is exact too: ₹150 - ₹90 = ₹60.
    overcharged = build_fare_audit_receipt(
        trip_id="fare-math-2",
        planned_distance_m=5000.0,
        planned_duration_s=600.0,
        vehicle_type="auto",
        actual_distance_m=5100.0,
        actual_duration_s=620.0,
        actual_fare_inr=150.0,
        hour_ist=12,
    )
    assert overcharged["fare_breakdown"]["overcharge_inr"] == 60.0
    assert overcharged["fare_breakdown"]["tariff_excess_inr"] == 58.2
    assert overcharged["verdict"]["label"] == "Potential Overcharge: +₹60"

    # Night auto expected fare: ₹90 × 1.5 = ₹135; actual ₹351 => overcharge ₹216.
    night_receipt = build_fare_audit_receipt(
        trip_id="fare-math-3",
        planned_distance_m=5000.0,
        planned_duration_s=600.0,
        vehicle_type="auto",
        actual_distance_m=13000.0,
        actual_duration_s=1300.0,
        actual_fare_inr=351.0,
        hour_ist=23,
    )
    assert night_receipt["fare_breakdown"]["expected_fare_inr"] == 135.0
    assert night_receipt["tariff"]["night_surcharge"]["is_night"] is True
    assert night_receipt["tariff"]["night_surcharge"]["multiplier"] == 1.5
    assert night_receipt["fare_breakdown"]["overcharge_inr"] == 216.0


def test_traffic_congestion_vs_commercial_detour_classification():
    assert DETOUR_INFLATION_THRESHOLD_PCT == 18.0

    # High duration increase (+150%) with minimal extra distance (+3%) is traffic congestion.
    traffic = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=5150.0,
        planned_duration_s=600.0,
        actual_duration_s=1500.0,
    )
    assert traffic["classification"] == "legitimate_traffic_delay"
    assert traffic["classification_label"] == "Legitimate traffic/roadblock delay"
    assert traffic["is_potential_fare_padding"] is False
    assert traffic["distance_inflation_above_threshold"] is False
    assert traffic["high_duration_increase"] is True
    assert traffic["traffic_justification"] == "traffic_congestion"
    assert traffic["traffic_congestion_ratio"] == 2.5

    # A live/simulated congestion ratio also justifies a longer route.
    congestion_justified = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=6800.0,
        planned_duration_s=600.0,
        actual_duration_s=600.0,
        traffic_congestion_ratio=1.8,
    )
    assert congestion_justified["classification"] == "legitimate_traffic_delay"
    assert congestion_justified["is_potential_fare_padding"] is False
    assert congestion_justified["traffic_justification"] == "traffic_congestion"

    # Documented roadblock/diversion justifies the extra distance even without congestion.
    diversion = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=6800.0,
        planned_duration_s=600.0,
        actual_duration_s=630.0,
        documented_diversion=True,
    )
    assert diversion["classification"] == "legitimate_traffic_delay"
    assert diversion["is_potential_fare_padding"] is False
    assert diversion["traffic_justification"] == "documented_diversion"

    # +36% distance with no traffic or roadblock justification is commercial fare padding.
    commercial = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=6800.0,
        planned_duration_s=600.0,
        actual_duration_s=630.0,
    )
    assert commercial["classification"] == "commercial_fare_padding_detour"
    assert commercial["classification_label"] == "Commercial fare-padding detour"
    assert commercial["is_potential_fare_padding"] is True
    assert commercial["distance_inflation_pct"] == 36.0
    assert commercial["extra_distance_m"] == 1800.0
    assert commercial["traffic_justification"] == "none"

    # 18% exactly is at the threshold, not strictly above it; 18.1% is flagged.
    at_threshold = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=5900.0,
        planned_duration_s=600.0,
        actual_duration_s=610.0,
    )
    assert at_threshold["distance_inflation_pct"] == 18.0
    assert at_threshold["classification"] == "fair_route"
    above_threshold = classify_route_detour(
        planned_distance_m=5000.0,
        actual_distance_m=5905.0,
        planned_duration_s=600.0,
        actual_duration_s=610.0,
    )
    assert above_threshold["classification"] == "commercial_fare_padding_detour"

    # Receipt: traffic delay with minimal extra distance is not flagged as overcharge.
    traffic_receipt = build_fare_audit_receipt(
        trip_id="traffic-case",
        planned_distance_m=5000.0,
        planned_duration_s=600.0,
        vehicle_type="auto",
        actual_distance_m=5150.0,
        actual_duration_s=1500.0,
        hour_ist=12,
    )
    assert traffic_receipt["route_audit"]["classification"] == "legitimate_traffic_delay"
    assert traffic_receipt["verdict"]["status"] == "fair_route"
    assert traffic_receipt["verdict"]["label"] == "Fair Route"
    assert traffic_receipt["verdict"]["is_potential_overcharge"] is False
    assert traffic_receipt["verdict"]["traffic_or_roadblock_justified"] is True

    # Receipt: commercial detour is flagged with the exact overcharge.
    detour_receipt = build_fare_audit_receipt(
        trip_id="detour-case",
        planned_distance_m=5000.0,
        planned_duration_s=600.0,
        vehicle_type="auto",
        actual_distance_m=6800.0,
        actual_duration_s=640.0,
        hour_ist=12,
    )
    assert detour_receipt["route_audit"]["classification"] == "commercial_fare_padding_detour"
    assert detour_receipt["verdict"]["status"] == "potential_overcharge"
    assert detour_receipt["verdict"]["label"] == "Potential Overcharge: +₹32.40"
    assert detour_receipt["verdict"]["is_potential_overcharge"] is True


def test_fare_audit_endpoint_receipt_and_validation(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route(5100.0, 720.0))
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

        res = client.get(f"/api/trips/{trip_id}/fare-audit?vehicle_type=auto&hour=12")
        assert res.status_code == 200
        receipt = res.json()
        assert receipt["receipt_type"] == "Trip Fare & Route Audit Receipt"
        assert receipt["trip"]["trip_id"] == trip_id
        assert receipt["trip"]["destination_label"] == "Indiranagar"
        assert receipt["tariff"]["advisory_id"] == "ka-bengaluru-auto-fare-card"
        assert receipt["fare_breakdown"]["expected_fare_inr"] == 91.8
        assert receipt["route_audit"]["classification"] == "fair_route"
        assert receipt["verdict"]["label"] == "Fair Route"
        assert verify_receipt_integrity(receipt) is True
        assert receipt["receipt_id"].startswith("WFAR-")

        # Commercial detour + reported fare at night: exact overcharge math.
        res2 = client.get(
            f"/api/trips/{trip_id}/fare-audit",
            params={
                "vehicle_type": "auto",
                "hour": 23,
                "actual_distance_m": 6800,
                "actual_duration_s": 640,
                "actual_fare": 300,
            },
        )
        assert res2.status_code == 200
        receipt2 = res2.json()
        assert receipt2["trip"]["distance_source"] == "request_override"
        assert receipt2["route_audit"]["classification"] == "commercial_fare_padding_detour"
        # Planned 5.1 km at night: (36 + 3.1×18) × 1.5 = 91.8 × 1.5 = 137.7.
        assert receipt2["fare_breakdown"]["expected_fare_inr"] == 137.7
        assert receipt2["fare_breakdown"]["overcharge_inr"] == 162.3
        assert receipt2["verdict"]["label"] == "Potential Overcharge: +₹162.30"
        assert verify_receipt_integrity(receipt2) is True

        # Traffic congestion ratio + duration increase with small distance inflation -> not flagged.
        res3 = client.get(
            f"/api/trips/{trip_id}/fare-audit",
            params={
                "vehicle_type": "auto",
                "hour": 12,
                "actual_distance_m": 5150,
                "traffic_congestion_ratio": 2.2,
            },
        )
        assert res3.status_code == 200
        receipt3 = res3.json()
        assert receipt3["route_audit"]["classification"] == "legitimate_traffic_delay"
        assert receipt3["verdict"]["label"] == "Fair Route"
        assert receipt3["verdict"]["is_potential_overcharge"] is False

        assert client.get("/api/trips/missing-trip/fare-audit").status_code == 404
        assert client.get(f"/api/trips/{trip_id}/fare-audit?vehicle_type=rocket").status_code == 422
        assert (
            client.get(f"/api/trips/{trip_id}/fare-audit?traffic_congestion_ratio=0.5").status_code
            == 422
        )


def test_safe_havens_endpoint_and_helplines(monkeypatch):
    emergency = get_emergency_numbers("IN")
    assert emergency["unified_emergency"] == "112"
    assert emergency["women_helpline"] == "181"
    assert emergency["women_helpline_1091"] == "1091"
    helpline_numbers = {item["number"] for item in emergency["helplines"]}
    assert {"112", "181", "1091"}.issubset(helpline_numbers)

    async def fake_safe_havens(lat: float, lng: float, radius_m: int = 5000):
        return [
            {
                "name": "St. Martha's 24x7 Emergency Hospital",
                "category": "hospital",
                "category_label": "24x7 Hospital",
                "is_safe_haven": True,
                "is_24x7": True,
                "is_24x7_verified": True,
                "distance_m": 420.0,
                "distance_km": 0.42,
                "direction": "North-East",
                "google_maps_navigation_url": "https://www.google.com/maps/dir/?api=1&destination=13.000000,77.600000&travelmode=driving",
                "navigation_url": "https://www.google.com/maps/dir/?api=1&destination=13.000000,77.600000&travelmode=driving",
            }
        ]

    monkeypatch.setattr("app.main.nearby_safe_havens", fake_safe_havens)
    with TestClient(app) as client:
        res = client.get("/api/safe-havens?lat=12.9716&lng=77.5946&radius_m=3000&limit=5&country=IN")
        assert res.status_code == 200
        body = res.json()
        assert body["count"] == 1
        assert body["results"][0]["name"] == "St. Martha's 24x7 Emergency Hospital"
        assert body["results"][0]["distance_m"] == 420.0
        assert body["results"][0]["direction"] == "North-East"
        assert "google.com/maps" in body["results"][0]["google_maps_navigation_url"]
        assert body["emergency_numbers"]["unified_emergency"] == "112"
        assert body["emergency_numbers"]["women_helpline"] == "181"
        assert body["emergency_numbers"]["women_helpline_1091"] == "1091"
        assert {item["number"] for item in body["primary_helplines"]} == {"112", "181", "1091"}
        assert body["dispatch_capability"] == "directory_lookup_only"

        assert client.get("/api/safe-havens?lat=200&lng=77.59").status_code == 422
        assert client.get("/api/safe-havens?lat=12.97&lng=77.59&radius_m=10").status_code == 422


def test_safe_haven_categorization_priority_and_direction(monkeypatch):
    assert _compass_direction(0) == "North"
    assert _compass_direction(90) == "East"
    assert _compass_direction(225) == "South-West"
    assert _safe_haven_24x7_status("fuel", {"opening_hours": "24/7"})[0] is True
    assert _safe_haven_24x7_status("fuel", {"opening_hours": "Mo-Fr 09:00-18:00"})[0] is False
    assert _safe_haven_24x7_status("hospital", {"emergency": "yes"})[0] is True
    assert _safe_haven_24x7_status("hospital", {})[0] is False

    elements = [
        {
            "type": "node",
            "lat": 12.9761,
            "lon": 77.5946,
            "tags": {"name": "24x7 Fuel Stop", "amenity": "fuel", "opening_hours": "24/7"},
        },
        {
            "type": "node",
            "lat": 12.9716,
            "lon": 77.6080,
            "tags": {"name": "Closed Govt Hospital", "amenity": "hospital", "opening_hours": "Mo-Sa 08:00-16:00"},
        },
        {
            "type": "node",
            "lat": 12.9580,
            "lon": 77.5946,
            "tags": {"name": "Emergency Care Hospital", "amenity": "hospital", "emergency": "yes"},
        },
        {
            "type": "node",
            "lat": 12.9716,
            "lon": 77.5880,
            "tags": {"name": "City Police Outpost", "amenity": "police", "police": "outpost"},
        },
        {
            "type": "node",
            "lat": 12.9720,
            "lon": 77.5950,
            "tags": {"name": "Random Cafe", "amenity": "cafe"},
        },
    ]

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"elements": elements}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, data=None):
            return FakeResponse()

    monkeypatch.setattr("app.places.httpx.AsyncClient", FakeAsyncClient)
    results = asyncio.run(nearby_safe_havens(12.9716, 77.5946, 3000))
    assert [item["name"] for item in results] == [
        "Emergency Care Hospital",
        "City Police Outpost",
        "24x7 Fuel Stop",
        "Closed Govt Hospital",
    ]
    assert results[0]["is_24x7_verified"] is True
    assert results[0]["category_label"] == "24x7 Hospital"
    assert results[1]["category_label"] == "Police Outpost"
    assert results[2]["category_label"] == "24x7 Fuel Station"
    assert results[3]["is_24x7_verified"] is False
    assert results[2]["direction"] == "North"
    assert results[3]["direction"] == "East"
    for item in results:
        assert item["google_maps_navigation_url"].startswith("https://www.google.com/maps/dir/?api=1")
        assert item["distance_m"] > 0


def test_delete_user_data_authenticated_and_anonymous(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route(1800.0, 300.0))
    suffix = uuid.uuid4().hex[:10]
    email_a = f"delete-a-{suffix}@wayora.test"
    email_b = f"delete-b-{suffix}@wayora.test"
    phone_a = "+9198" + str(int(uuid.uuid4().int % 10**8)).zfill(8)
    phone_b = "+9197" + str(int(uuid.uuid4().int % 10**8)).zfill(8)
    phone_anon = "+9196" + str(int(uuid.uuid4().int % 10**8)).zfill(8)
    device_token = f"fcm-delete-{uuid.uuid4()}"

    with TestClient(app) as client:
        reg_a = client.post(
            "/api/auth/register",
            json={"email": email_a, "full_name": "Delete Me", "password": "Password123!"},
        )
        assert reg_a.status_code == 200
        token_a = reg_a.json()["access_token"]
        user_a_id = reg_a.json()["user"]["id"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        reg_b = client.post(
            "/api/auth/register",
            json={"email": email_b, "full_name": "Keep Me", "password": "Password123!"},
        )
        assert reg_b.status_code == 200
        token_b = reg_b.json()["access_token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        trip_a = client.post(
            "/api/trips",
            headers=headers_a,
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Delete Me Trip",
            },
        ).json()["trip_id"]
        trip_b = client.post(
            "/api/trips",
            headers=headers_b,
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Keep Me Trip",
            },
        ).json()["trip_id"]
        contact_a = client.post(
            "/api/contacts",
            headers=headers_a,
            json={"name": "Delete Contact", "phone_e164": phone_a, "relationship": "Friend"},
        ).json()
        contact_b = client.post(
            "/api/contacts",
            headers=headers_b,
            json={"name": "Keep Contact", "phone_e164": phone_b, "relationship": "Friend"},
        ).json()
        share_a = client.post(
            f"/api/trips/{trip_a}/share",
            headers=headers_a,
            json={"passenger_consent": True, "expires_minutes": 60},
        )
        assert share_a.status_code == 200
        share_token = share_a.json()["share_token"]
        device = client.post(
            "/api/devices/register",
            headers=headers_a,
            json={"device_token": device_token, "platform": "android"},
        )
        assert device.status_code == 200

        deleted = client.delete("/api/users/me/data", headers=headers_a)
        assert deleted.status_code == 200
        body = deleted.json()
        assert body["deleted"] is True
        assert body["scope"] == "authenticated_user"
        assert body["user_id"] == user_a_id
        counts = body["deleted_counts"]
        assert counts["trips"] == 1
        assert counts["trusted_contacts"] == 1
        assert counts["trip_shares"] == 1
        assert counts["audit_events"] >= 2  # trip_started + live_share_enabled
        assert counts["device_tokens"] == 1
        assert counts["user_account"] == 1

        # Account, token, trip and share are all gone.
        assert client.get("/api/auth/me", headers=headers_a).status_code == 401
        # The deleted account's bearer token is rejected before any resource lookup.
        assert client.get(f"/api/trips/{trip_a}", headers=headers_a).status_code == 401
        assert client.get(f"/api/share/{share_token}").status_code == 404
        assert client.delete(f"/api/contacts/{contact_a['id']}", headers=headers_a).status_code == 401
        assert client.delete(f"/api/contacts/{contact_a['id']}").status_code == 404

        # Other users' data is untouched.
        assert client.get(f"/api/trips/{trip_b}", headers=headers_b).status_code == 200
        contacts_b = client.get("/api/contacts", headers=headers_b).json()
        assert any(item["phone_e164"] == phone_b for item in contacts_b)

        # Anonymous scope deletion removes only anonymous records.
        anon_trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9816, "lng": 77.6046},
                "destination_label": "Anonymous Trip",
            },
        ).json()["trip_id"]
        anon_contact = client.post(
            "/api/contacts",
            json={"name": "Anon Contact", "phone_e164": phone_anon, "relationship": "Friend"},
        ).json()
        anon_deleted = client.delete("/api/users/me/data")
        assert anon_deleted.status_code == 200
        anon_body = anon_deleted.json()
        assert anon_body["deleted"] is True
        assert anon_body["scope"] == "anonymous"
        assert anon_body["deleted_counts"]["trips"] >= 1
        assert anon_body["deleted_counts"]["trusted_contacts"] >= 1
        assert client.get(f"/api/trips/{anon_trip}").status_code == 404
        assert client.delete(f"/api/contacts/{anon_contact['id']}").status_code == 404
        # Authenticated user B still intact after anonymous deletion.
        assert client.get(f"/api/trips/{trip_b}", headers=headers_b).status_code == 200
        assert any(
            item["phone_e164"] == phone_b for item in client.get("/api/contacts", headers=headers_b).json()
        )
