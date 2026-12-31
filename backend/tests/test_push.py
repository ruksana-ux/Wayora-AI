import asyncio
import json
import uuid
from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from app import push
from app.alerts import dispatch_high_priority_alert_push
from app.config import settings
from app.main import app
from app.schemas import Coordinate


def _high_alert() -> dict:
    return {
        "type": "safety_alert",
        "trip_id": "trip-1234567890",
        "risk_level": "high",
        "risk_score": 82,
        "deviation_m": 420.5,
        "lat": 12.9716,
        "lng": 77.5946,
        "message": "Significant route or stop anomaly detected. Please verify your route and check in.",
        "reasons": ["Persistent deviation", "Large route-corridor deviation (>300m)"],
    }


def _fake_credentials_json(project_id: str = "wayora-test") -> str:
    return json.dumps(
        {
            "type": "service_account",
            "project_id": project_id,
            "client_email": f"push@{project_id}.iam.gserviceaccount.com",
            "private_key": "-----BEGIN PRIVATE KEY-----\nfake-key-for-unit-test\n-----END PRIVATE KEY-----\n",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )


def test_device_register_upserts_token():
    token = f"fcm-test-{uuid.uuid4()}"
    with TestClient(app) as client:
        first = client.post(
            "/api/devices/register",
            json={"user_id": "mobile-user-1", "device_token": token, "platform": "android"},
        )
        assert first.status_code == 200
        body = first.json()
        assert body["registered"] is True
        assert body["platform"] == "android"
        assert body["user_id"] == "mobile-user-1"
        assert body["device_token_preview"] != token
        assert body["device_token_preview"].endswith(token[-4:])
        assert body["updated_at"]

        second = client.post(
            "/api/devices/register",
            json={"user_id": "mobile-user-2", "device_token": token, "platform": "ios"},
        )
        assert second.status_code == 200
        body2 = second.json()
        assert body2["id"] == body["id"]
        assert body2["platform"] == "ios"
        assert body2["user_id"] == "mobile-user-2"

        bad_platform = client.post(
            "/api/devices/register",
            json={"device_token": token, "platform": "windows"},
        )
        assert bad_platform.status_code == 422

        blank_token = client.post(
            "/api/devices/register",
            json={"device_token": "   ", "platform": "android"},
        )
        assert blank_token.status_code == 422


def test_device_register_authenticated_user_overrides_body_user_id():
    email = f"push-{uuid.uuid4().hex[:8]}@wayora.test"
    device_token = f"fcm-auth-{uuid.uuid4()}"
    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"email": email, "full_name": "Push Tester", "password": "Password123!"},
        )
        assert reg.status_code == 200
        user_id = reg.json()["user"]["id"]
        access_token = reg.json()["access_token"]

        res = client.post(
            "/api/devices/register",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"user_id": "spoofed-user", "device_token": device_token, "platform": "android"},
        )
        assert res.status_code == 200
        assert res.json()["user_id"] == user_id


def test_device_register_blocks_cross_account_token_reassignment():
    token = f"fcm-reassign-{uuid.uuid4()}"
    with TestClient(app) as client:
        def create_user(label: str) -> str:
            res = client.post(
                "/api/auth/register",
                json={
                    "email": f"push-{label}-{uuid.uuid4().hex[:8]}@wayora.test",
                    "full_name": f"Push {label}",
                    "password": "Password123!",
                },
            )
            assert res.status_code == 200
            return res.json()["access_token"]

        first_token = create_user("owner")
        second_token = create_user("other")

        first = client.post(
            "/api/devices/register",
            headers={"Authorization": f"Bearer {first_token}"},
            json={"device_token": token, "platform": "android"},
        )
        assert first.status_code == 200

        blocked = client.post(
            "/api/devices/register",
            headers={"Authorization": f"Bearer {second_token}"},
            json={"device_token": token, "platform": "android"},
        )
        assert blocked.status_code == 403

        refreshed = client.post(
            "/api/devices/register",
            headers={"Authorization": f"Bearer {first_token}"},
            json={"device_token": token, "platform": "ios"},
        )
        assert refreshed.status_code == 200
        assert refreshed.json()["id"] == first.json()["id"]
        assert refreshed.json()["platform"] == "ios"


def test_build_fcm_message_high_priority_android_formatting():
    message = push.build_fcm_message("device-token-xyz", _high_alert())["message"]
    assert message["token"] == "device-token-xyz"
    assert message["android"]["priority"] == "high"
    notification = message["android"]["notification"]
    assert notification["channel_id"] == "wayora_sos_alerts"
    assert notification["sound"] == "default"
    assert notification["default_sound"] is True
    assert notification["default_vibrate_timings"] is True
    assert notification["vibrate_timing"] == push.SOS_VIBRATION_PATTERN
    assert notification["visibility"] == "PUBLIC"
    assert notification["notification_priority"] == "PRIORITY_MAX"
    assert message["notification"]["title"].startswith("Wayora AI Level-3")
    assert message["data"]["risk_level"] == "high"
    assert message["data"]["emergency_level"] == "3"
    assert message["data"]["channel_id"] == "wayora_sos_alerts"
    assert message["data"]["priority"] == "high"
    assert message["data"]["sound"] == "default"
    assert message["data"]["vibrate"] == "true"
    assert all(isinstance(value, str) for value in message["data"].values())


def test_dispatch_dry_run_builds_payload_and_never_claims_delivery(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", "")
    result = asyncio.run(
        push.dispatch_high_priority_push(["device-token-123456"], _high_alert())
    )
    assert result["mode"] == "dry_run"
    assert result["configured"] is False
    assert result["verified_delivery"] is False
    assert result["verified_deliveries"] == 0
    assert result["sent"] == 0
    assert result["attempted"] == 0
    assert result["total_tokens"] == 1
    outcome = result["outcomes"][0]
    assert outcome["sent"] is False
    assert outcome["verified_delivery"] is False
    payload = outcome["payload"]
    assert payload["android"]["priority"] == "high"
    assert payload["android"]["notification"]["channel_id"] == "wayora_sos_alerts"
    assert payload["android"]["notification"]["default_vibrate_timings"] is True
    assert payload["notification"]["title"].startswith("Wayora AI Level-3")


def test_dispatch_maps_medium_to_level_2_and_skips_low(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", "")
    medium = asyncio.run(
        push.dispatch_high_priority_push(
            ["token-medium-1234"],
            {"type": "safety_alert", "trip_id": "trip-medium", "risk_level": "medium", "risk_score": 42},
        )
    )
    assert medium["mode"] == "dry_run"
    assert medium["outcomes"][0]["payload"]["data"]["emergency_level"] == "2"
    assert medium["outcomes"][0]["payload"]["notification"]["title"].startswith("Wayora AI Level-2")

    low = asyncio.run(
        push.dispatch_high_priority_push(
            ["token-low-1234"],
            {"type": "telemetry_result", "trip_id": "trip-low", "risk_level": "low", "risk_score": 10},
        )
    )
    assert low["mode"] == "skipped"
    assert low["verified_delivery"] is False
    assert low["sent"] == 0


def test_dispatch_configured_mode_uses_fcm_http_v1(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", _fake_credentials_json("wayora-test"))
    calls = []

    async def fake_token(credentials):
        assert credentials["project_id"] == "wayora-test"
        return "fake-access-token"

    async def fake_post(**kwargs):
        calls.append(kwargs)
        return {
            "ok": True,
            "status_code": 200,
            "message_name": f"projects/wayora-test/messages/{len(calls)}",
            "error": None,
        }

    monkeypatch.setattr(push, "get_fcm_access_token", fake_token)
    monkeypatch.setattr(push, "post_fcm_message", fake_post)

    result = asyncio.run(
        push.dispatch_high_priority_push(["tok-one-123456", "tok-two-123456"], _high_alert())
    )
    assert result["mode"] == "live"
    assert result["configured"] is True
    assert result["verified_delivery"] is True
    assert result["sent"] == 2
    assert result["verified_deliveries"] == 2
    assert len(calls) == 2
    first = calls[0]
    assert first["project_id"] == "wayora-test"
    assert first["access_token"] == "fake-access-token"
    message = first["message"]["message"]
    assert message["token"] == "tok-one-123456"
    assert message["android"]["priority"] == "high"
    assert message["android"]["notification"]["channel_id"] == "wayora_sos_alerts"
    assert message["android"]["notification"]["vibrate_timing"] == push.SOS_VIBRATION_PATTERN
    assert message["data"]["emergency_level"] == "3"
    assert result["outcomes"][0]["verified_delivery"] is True
    assert calls[1]["message"]["message"]["token"] == "tok-two-123456"


def test_dispatch_configured_provider_failure_keeps_verified_false(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", _fake_credentials_json("wayora-test"))

    async def fake_token(credentials):
        return "fake-access-token"

    async def fake_post(**kwargs):
        return {
            "ok": False,
            "status_code": 503,
            "message_name": None,
            "error": "Service unavailable",
        }

    monkeypatch.setattr(push, "get_fcm_access_token", fake_token)
    monkeypatch.setattr(push, "post_fcm_message", fake_post)

    result = asyncio.run(push.dispatch_high_priority_push(["tok-fail-123456"], _high_alert()))
    assert result["mode"] == "live"
    assert result["configured"] is True
    assert result["sent"] == 0
    assert result["verified_delivery"] is False
    assert "Service unavailable" in result["outcomes"][0]["detail"]


def test_invalid_firebase_credentials_are_reported_without_crashing(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", "{not-valid-json")
    result = asyncio.run(push.dispatch_high_priority_push(["tok-bad-config"], _high_alert()))
    assert result["mode"] == "misconfigured"
    assert result["verified_delivery"] is False
    assert result["sent"] == 0
    assert "not valid JSON" in result["detail"]


def test_post_fcm_message_builds_http_v1_request():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["content_type"] = request.headers.get("content-type")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"name": "projects/wayora-test/messages/abc"})

    transport = httpx.MockTransport(handler)

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await push.post_fcm_message(
                project_id="wayora-test",
                access_token="fake-token",
                message=push.build_fcm_message("tok-http-1234", _high_alert()),
                client=client,
            )

    result = asyncio.run(run())
    assert result["ok"] is True
    assert result["message_name"] == "projects/wayora-test/messages/abc"
    assert captured["url"] == "https://fcm.googleapis.com/v1/projects/wayora-test/messages:send"
    assert captured["auth"] == "Bearer fake-token"
    assert captured["content_type"] == "application/json"
    assert captured["body"]["message"]["android"]["priority"] == "high"
    assert captured["body"]["message"]["android"]["notification"]["channel_id"] == "wayora_sos_alerts"


def test_alerts_hook_skips_low_and_dispatches_medium(monkeypatch):
    monkeypatch.setattr(settings, "firebase_credentials_json", "")
    low = asyncio.run(
        dispatch_high_priority_alert_push(
            ["tok-low-1234"],
            {"type": "telemetry_result", "trip_id": "trip-low", "risk_level": "low", "risk_score": 10},
        )
    )
    assert low["mode"] == "skipped"
    medium = asyncio.run(
        dispatch_high_priority_alert_push(
            ["tok-medium-1234"],
            {
                "type": "safety_alert",
                "trip_id": "trip-medium",
                "risk_level": "medium",
                "risk_score": 45,
                "reasons": ["Persistent deviation"],
            },
        )
    )
    assert medium["mode"] == "dry_run"
    assert medium["outcomes"][0]["payload"]["data"]["emergency_level"] == "2"


def _fake_route_for_push_tests():
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, Coordinate(lat=12.9750, lng=77.6177), destination],
            "distance_m": 5100.0,
            "duration_s": 720.0,
        }

    return fake_route


def test_telemetry_alert_hooks_push_alongside_websocket_pipeline(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route_for_push_tests())
    captured = []

    async def fake_dispatch(tokens, alert_payload, solo_mode=False):
        captured.append(
            {
                "tokens": [token.device_token for token in tokens],
                "alert": alert_payload,
                "solo_mode": solo_mode,
            }
        )
        return {
            "provider": "fcm",
            "mode": "dry_run",
            "configured": False,
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": len(tokens),
            "detail": "test",
            "outcomes": [],
        }

    monkeypatch.setattr("app.main.dispatch_high_priority_alert_push", fake_dispatch)
    device_token = f"fcm-telemetry-{uuid.uuid4()}"

    with TestClient(app) as client:
        reg = client.post(
            "/api/devices/register",
            json={"device_token": device_token, "platform": "android"},
        )
        assert reg.status_code == 200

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

        sim = client.post(f"/api/trips/{trip_id}/simulate", json={"scenario": "off_route_scam"})
        assert sim.status_code == 200
        assert sim.json()["final"]["type"] == "safety_alert"

    matching = [call for call in captured if call["alert"]["trip_id"] == trip_id]
    assert matching, "expected high-priority push dispatch for the safety alert"
    assert all(call["alert"]["risk_level"] in ("medium", "high") for call in matching)
    assert any(device_token in call["tokens"] for call in matching)


def test_sos_endpoint_dispatches_high_priority_push_and_returns_safe_summary(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route_for_push_tests())
    captured = []

    async def fake_dispatch(tokens, alert_payload, solo_mode=False):
        captured.append(
            {
                "tokens": [token.device_token for token in tokens],
                "alert": alert_payload,
            }
        )
        return {
            "provider": "fcm",
            "mode": "dry_run",
            "configured": False,
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": len(tokens),
            "detail": "dry-run test",
            "outcomes": [{"token_preview": "test...", "sent": False, "verified_delivery": False}],
        }

    monkeypatch.setattr("app.main.dispatch_high_priority_alert_push", fake_dispatch)
    device_token = f"fcm-sos-{uuid.uuid4()}"

    with TestClient(app) as client:
        reg = client.post(
            "/api/devices/register",
            json={"device_token": device_token, "platform": "android"},
        )
        assert reg.status_code == 200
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
        res = client.post(
            f"/api/trips/{trip_id}/sos",
            json={"trip_id": trip_id, "reason": "Test SOS", "user_confirmed": True},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["push"]["mode"] == "dry_run"
        assert body["push"]["verified_delivery"] is False
        assert body["push"]["total_tokens"] >= 1
        assert "outcomes" not in body["push"]

    assert captured, "expected SOS to invoke high-priority push dispatch"
    assert captured[0]["alert"]["type"] == "user_sos"
    assert captured[0]["alert"]["risk_level"] == "high"
    assert device_token in captured[0]["tokens"]


def test_fallback_event_sync_endpoint_persists_and_lists_event(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route_for_push_tests())
    event_id = f"fallback-{uuid.uuid4().hex[:10]}"
    base_payload = {
        "event_id": event_id,
        "risk_level": "high",
        "risk_score": 82,
        "trigger": "simulated_offline_test",
        "lat": 12.9716,
        "lng": 77.5946,
        "maps_url": "https://maps.google.com/?q=12.971600,77.594600",
        "vehicle_registration": "KA01AB1234",
        "message": "Wayora SOS L3 HIGH | Trip: trip-test | GPS: 12.971600, 77.594600 | Map: https://maps.google.com/?q=12.971600,77.594600 | Vehicle: KA01AB1234",
        "contacts": ["+919876543210"],
        "sms_status": "sms_handled",
        "sms_result": "SMS composer handed to device messaging app (result: unknown); delivery is not verified by the app.",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    with TestClient(app) as client:
        trip = client.post(
            "/api/trips",
            json={
                "origin": {"lat": 12.9716, "lng": 77.5946},
                "destination": {"lat": 12.9784, "lng": 77.6408},
                "destination_label": "Indiranagar",
            },
        ).json()
        trip_id = trip["trip_id"]
        res = client.post(
            f"/api/trips/{trip_id}/fallback-events",
            json={**base_payload, "trip_id": trip_id},
        )
        assert res.status_code == 200
        assert res.json()["synced"] is True
        assert res.json()["event_id"] == event_id

        events = client.get(f"/api/trips/{trip_id}/events").json()
        assert any(event["event_type"] == "offline_sms_fallback" for event in events)

        mismatch = client.post(
            f"/api/trips/{trip_id}/fallback-events",
            json={**base_payload, "trip_id": "different-trip"},
        )
        assert mismatch.status_code == 400

        simulated_trip_id = f"SIM-{uuid.uuid4().hex[:10]}"
        simulated = client.post(
            f"/api/trips/{simulated_trip_id}/fallback-events",
            json={
                **base_payload,
                "trip_id": simulated_trip_id,
                "event_id": f"{event_id}-sim",
                "trigger": "simulated_offline_test",
            },
        )
        assert simulated.status_code == 200
        assert simulated.json()["synced"] is True
