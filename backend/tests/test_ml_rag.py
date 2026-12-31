import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.copilot import generate_copilot_guidance
from app.main import app
from app.ml_anomaly import FEATURE_KEYS, analyze_kinematic_anomaly
from app.rag import get_helplines, knowledge_base_info, retrieve_advisories
from app.risk import assess_point
from app.schemas import Coordinate


DAY_UTC = datetime(2026, 12, 31, 6, 0, tzinfo=timezone.utc)  # 11:30 IST


def _fake_route():
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, Coordinate(lat=12.9750, lng=77.6177), destination],
            "distance_m": 5100.0,
            "duration_s": 720.0,
        }

    return fake_route


def _normal_history(n: int = 6) -> list[dict]:
    return [
        {
            "lat": 12.9716 + i * 0.001,
            "lng": 77.5946 + i * 0.005,
            "speed_mps": 9.5,
            "heading": 90.0,
            "recorded_at": DAY_UTC + timedelta(seconds=i * 20),
            "deviation_m": 10.0,
        }
        for i in range(n)
    ]


def _chaotic_history(n: int = 6) -> list[dict]:
    speeds = [4.0, 18.0, 2.0, 22.0, 5.0, 16.0]
    headings = [0.0, 170.0, 20.0, 190.0, 10.0, 180.0]
    deviations = [20.0, 200.0, 400.0, 450.0, 600.0, 700.0]
    return [
        {
            "lat": 12.9716 + i * 0.001,
            "lng": 77.5946 + i * 0.005,
            "speed_mps": speeds[i % len(speeds)],
            "heading": headings[i % len(headings)],
            "recorded_at": DAY_UTC + timedelta(seconds=i * 20),
            "deviation_m": deviations[i % len(deviations)],
        }
        for i in range(n)
    ]


def test_hybrid_ml_anomaly_scoring_and_explainability():
    normal = analyze_kinematic_anomaly(
        _normal_history(),
        deviation_m=10.0,
        consecutive_deviations=0,
        stopped_seconds=0.0,
        now=DAY_UTC,
    )
    chaotic = analyze_kinematic_anomaly(
        _chaotic_history(),
        deviation_m=700.0,
        consecutive_deviations=4,
        stopped_seconds=0.0,
        actual_distance_m=8200.0,
        planned_distance_m=5100.0,
        now=DAY_UTC,
    )

    assert set(FEATURE_KEYS).issubset(chaotic["kinematic_features"].keys())
    assert normal["ml_anomaly_score"] < 20
    assert chaotic["ml_anomaly_score"] >= 70
    assert chaotic["ml_anomaly_score"] > normal["ml_anomaly_score"]
    assert chaotic["is_anomaly"] is True
    assert chaotic["model"] == "hybrid_statistical_isolation_forest_v1"

    factor_names = {factor["factor"] for factor in chaotic["contributing_factors"]}
    assert "speed_variance" in factor_names
    assert "heading_reversal_rate" in factor_names
    assert "detour_progression_rate" in factor_names
    assert all("contribution" in factor and "label" in factor for factor in chaotic["contributing_factors"])


def test_deterministic_floor_is_preserved_in_hybrid_breakdown():
    route = [Coordinate(lat=12.9716, lng=77.5946), Coordinate(lat=12.9784, lng=77.6408)]

    plain = assess_point(
        route[0], route, speed_mps=10.0, stopped_seconds=0, deviation_m=15.0, solo_mode=False
    )
    assert plain["risk_score"] == 0
    assert plain["risk_level"] == "low"
    assert plain["deterministic_score"] == 0
    assert plain["ml_anomaly_score"] == 0
    assert plain["contributing_factors"] == []

    high_det = assess_point(
        route[0],
        route,
        speed_mps=9.0,
        stopped_seconds=0,
        deviation_m=450.0,
        solo_mode=True,
        consecutive_deviations=3,
        ml_anomaly={"ml_anomaly_score": 20, "contributing_factors": []},
    )
    assert high_det["deterministic_score"] == 80
    # ML must never lower the deterministic safety floor.
    assert high_det["risk_score"] >= high_det["deterministic_score"]
    assert high_det["risk_level"] == "high"

    raised = assess_point(
        route[0],
        route,
        speed_mps=9.0,
        stopped_seconds=0,
        deviation_m=160.0,
        solo_mode=False,
        consecutive_deviations=1,
        ml_anomaly={
            "ml_anomaly_score": 80,
            "contributing_factors": [
                {"factor": "stop_duration_spike", "label": "Unusual stop-duration spike", "source": "ml", "contribution": 12.0}
            ],
        },
    )
    assert raised["deterministic_score"] == 35
    assert raised["ml_anomaly_score"] == 80
    assert raised["risk_score"] > raised["deterministic_score"]
    sources = {factor["source"] for factor in raised["contributing_factors"]}
    assert "deterministic" in sources and "ml" in sources


def test_rag_retrieval_for_fares_airport_scams_and_helplines():
    info = knowledge_base_info()
    assert info["requires_external_api"] is False
    assert info["document_count"] >= 8

    fare_results = retrieve_advisories(
        "auto fare at night in Bengaluru",
        city="Bengaluru",
        hour=23,
        anomaly_type="off_route",
    )
    assert fare_results
    assert fare_results[0]["id"] in ("ka-bengaluru-auto-fare-card", "night-surcharge-safety-advisory")
    combined = " ".join(
        [fare_results[0]["summary"], *fare_results[0]["rules"]]
    )
    assert "₹36" in combined or "₹54" in combined
    assert "10:00 PM" in combined
    assert "5:00 AM" in combined
    assert "1.5" in combined

    airport_results = retrieve_advisories(
        "airport taxi scam meter tampering",
        city="Bengaluru",
        hour=10,
    )
    assert airport_results[0]["id"] == "blr-airport-taxi-scam-playbook"
    airport_text = (airport_results[0]["summary"] + " " + airport_results[0]["content"]).lower()
    assert "prepaid" in airport_text
    assert "toll" in airport_text

    scam_results = retrieve_advisories("meter not working fixed fare overcharge")
    assert scam_results[0]["id"] == "meter-tampering-playbook"

    helpline_results = retrieve_advisories("women helpline emergency 112 181", city="Bengaluru")
    assert helpline_results[0]["id"] == "national-helplines-india"
    helpline_text = " ".join(helpline_results[0]["rules"]) + " " + helpline_results[0]["summary"]
    assert "112" in helpline_text
    assert "181" in helpline_text
    helpline_numbers = {item["number"] for item in get_helplines()}
    assert {"112", "181"}.issubset(helpline_numbers)


def test_copilot_cites_grounded_local_advisories_and_fare_rules():
    fare_guidance = generate_copilot_guidance(
        risk_score=80,
        risk_level="high",
        deviation_m=450.0,
        reasons=["Large route-corridor deviation (>300m)"],
        question="What is the auto fare at night in Bengaluru?",
        solo_mode=True,
        city="Bengaluru",
        hour=23,
    )
    assert fare_guidance["decision_authority"] == "deterministic_rules_only"
    assert fare_guidance["deterministic_risk_score"] == 80
    assert fare_guidance["citations"]
    assert fare_guidance["citations"][0]["id"] in (
        "ka-bengaluru-auto-fare-card",
        "night-surcharge-safety-advisory",
    )
    assert any(
        any("₹36" in rule or "₹54" in rule for rule in citation["rules"])
        for citation in fare_guidance["citations"]
    )
    assert "10:00 PM" in fare_guidance["summary"]
    assert fare_guidance["rag"]["requires_external_api"] is False

    scam_guidance = generate_copilot_guidance(
        risk_score=80,
        risk_level="high",
        deviation_m=460.0,
        reasons=["Large route-corridor deviation (>300m)"],
        question="Is this a scam?",
        solo_mode=True,
    )
    assert "80/100" in scam_guidance["summary"]
    assert "not proof of a scam" in scam_guidance["summary"].lower()
    assert scam_guidance["citations"]
    assert scam_guidance["decision_authority"] == "deterministic_rules_only"


def test_metrics_endpoint_and_hybrid_telemetry_breakdown(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())

    with TestClient(app) as client:
        before = client.get("/api/metrics")
        assert before.status_code == 200
        before_body = before.json()

        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9784, "lng": 77.6408},
                "destination_label": "Indiranagar",
                "solo_mode": True,
            },
        )
        assert trip.status_code == 200
        trip_id = trip.json()["trip_id"]

        # One REST telemetry call records a GPS ingestion latency sample.
        telemetry_res = client.post(
            "/api/telemetry",
            json={
                "trip_id": trip_id,
                "lat": 12.9729,
                "lng": 77.6040,
                "speed_mps": 9.5,
                "heading": 90.0,
                "recorded_at": DAY_UTC.isoformat(),
            },
        )
        assert telemetry_res.status_code == 200
        telem = telemetry_res.json()
        assert "deterministic_score" in telem
        assert "ml_anomaly_score" in telem
        assert "contributing_factors" in telem
        assert telem["risk_score"] >= telem["deterministic_score"]

        sim = client.post(f"/api/trips/{trip_id}/simulate", json={"scenario": "off_route_scam"})
        assert sim.status_code == 200
        final = sim.json()["final"]
        assert final["type"] == "safety_alert"
        assert final["deterministic_score"] >= 80
        assert final["risk_score"] >= final["deterministic_score"]
        assert "ml_anomaly_score" in final and "contributing_factors" in final
        assert final["contributing_factors"]

        after = client.get("/api/metrics")
        assert after.status_code == 200
        body = after.json()

        for key in (
            "gps_ingestion_latency_ms",
            "gps_ingestion_latency_p50_ms",
            "gps_ingestion_latency_p95_ms",
            "active_websocket_connections",
            "total_trips_monitored",
            "alerts_dispatched",
        ):
            assert key in body

        latency = body["gps_ingestion_latency_ms"]
        assert latency["count"] >= 1
        assert latency["p50"] >= 0
        assert latency["p95"] >= latency["p50"]
        assert body["total_trips_monitored"] >= before_body["total_trips_monitored"] + 1
        assert body["alerts_dispatched"] >= before_body["alerts_dispatched"] + 1


def test_websocket_gps_streaming_updates_metrics_and_alerts(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())

    with TestClient(app) as client:
        before = client.get("/api/metrics").json()
        trip_id = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9784, "lng": 77.6408},
                "destination_label": "Indiranagar",
                "solo_mode": True,
            },
        ).json()["trip_id"]

        base_time = datetime.now(timezone.utc)
        with client.websocket_connect(f"/ws/trips/{trip_id}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "ws_connected"

            during = client.get("/api/metrics").json()
            assert during["active_websocket_connections"] >= 1

            messages = []
            for idx in range(5):
                frac = idx / 4
                lat = 12.9716 + (12.9784 - 12.9716) * frac
                lng = 77.5946 + (77.6408 - 77.5946) * frac
                if idx >= 2:
                    lat += 0.0045
                    lng += 0.0030
                ws.send_text(
                    json.dumps(
                        {
                            "lat": round(lat, 6),
                            "lng": round(lng, 6),
                            "speed_mps": 9.5,
                            "heading": 90.0,
                            "recorded_at": (base_time + timedelta(seconds=idx * 20)).isoformat(),
                        }
                    )
                )
                messages.append(ws.receive_json())

            assert messages[-1]["type"] == "safety_alert"
            assert messages[-1]["risk_score"] >= messages[-1]["deterministic_score"]
            assert "contributing_factors" in messages[-1]

        after = client.get("/api/metrics").json()
        assert after["gps_ingestion_latency_ms"]["count"] >= before["gps_ingestion_latency_ms"]["count"] + 5
        assert after["alerts_dispatched"] >= before["alerts_dispatched"] + 1
        assert after["active_websocket_connections"] < during["active_websocket_connections"] + 1
        assert after["active_websocket_connections"] >= 0
