import json
import logging
import sqlite3
import uuid

from fastapi.testclient import TestClient

from app import main
from app.code_phrase import (
    DEFAULT_CODE_PHRASE,
    normalize_code_phrase,
    transcript_matches_code_phrase,
)
from app.db import RESOLVED_DATABASE_URL
from app.main import app
from app.schemas import Coordinate


def _fake_route(distance_m: float = 2400.0, duration_s: float = 420.0):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": distance_m,
            "duration_s": duration_s,
        }

    return fake_route


def _sqlite_path() -> str:
    if not RESOLVED_DATABASE_URL.startswith("sqlite"):
        return ""
    return RESOLVED_DATABASE_URL.replace("sqlite+aiosqlite:///", "", 1)


def _register(client: TestClient, prefix: str = "silent-sos") -> tuple[str, dict]:
    suffix = uuid.uuid4().hex[:10]
    email = f"{prefix}-{suffix}@wayora.test"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": "Silent SOS Tester", "password": "Password123!"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def _create_trip(client: TestClient, headers: dict, label: str = "Silent SOS Trip") -> str:
    response = client.post(
        "/api/trips",
        headers=headers,
        json={
            "origin": {"lat": 12.9716, "lng": 77.5946},
            "destination": {"lat": 12.9816, "lng": 77.6046},
            "destination_label": label,
            "solo_mode": True,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["trip_id"]


def test_code_phrase_configuration_hashes_phrase_and_defaults(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    with TestClient(app) as client:
        user_id, headers = _register(client, "codephrase")
        initial = client.get("/api/users/me/code-phrase", headers=headers)
        assert initial.status_code == 200
        initial_body = initial.json()
        assert initial_body["configured"] is False
        assert initial_body["is_default"] is True
        assert initial_body["word_count"] == 6
        assert initial_body["default_phrase"] == DEFAULT_CODE_PHRASE

        # Too short / single-word phrases are rejected.
        assert client.post("/api/users/me/code-phrase", headers=headers, json={"code_phrase": "hi"}).status_code == 422
        assert client.post("/api/users/me/code-phrase", headers=headers, json={"code_phrase": "hello"}).status_code == 422
        assert client.post("/api/users/me/code-phrase", headers=headers, json={"code_phrase": "   "}).status_code == 422

        # Accepts both `code_phrase` and the `phrase` alias, normalized safely.
        saved = client.post(
            "/api/users/me/code-phrase",
            headers=headers,
            json={"phrase": "  The Blue, Elephant... Remembers RAIN!  "},
        )
        assert saved.status_code == 200, saved.text
        saved_body = saved.json()
        assert saved_body["configured"] is True
        assert saved_body["is_default"] is False
        assert saved_body["word_count"] == 5
        assert saved_body["updated_at"]
        assert "elephant" not in saved.text.lower()
        assert "remembers" not in saved.text.lower()

        fetched = client.get("/api/users/me/code-phrase", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["configured"] is True
        assert fetched.json()["word_count"] == 5
        assert fetched.json()["is_default"] is False

    # Verify only a salted hash is persisted, never the raw phrase.
    sqlite_path = _sqlite_path()
    if sqlite_path:
        conn = sqlite3.connect(sqlite_path, timeout=15)
        try:
            row = conn.execute(
                "SELECT phrase_hash, phrase_salt, word_count FROM code_phrase_configs WHERE owner_id = ?",
                (user_id,),
            ).fetchone()
            assert row is not None
            phrase_hash, phrase_salt, word_count = row
            assert len(phrase_hash) == 64
            assert len(phrase_salt) == 32
            assert word_count == 5
            assert phrase_hash != normalize_code_phrase("The Blue Elephant Remembers Rain")
            assert "elephant" not in (phrase_hash + phrase_salt).lower()
        finally:
            conn.close()


def test_silent_sos_normalized_transcript_matching_and_non_match_rejection(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    with TestClient(app) as client:
        _, headers = _register(client, "silentmatch")
        trip_id = _create_trip(client, headers)
        saved = client.post(
            "/api/users/me/code-phrase",
            headers=headers,
            json={"code_phrase": "The blue elephant remembers rain"},
        )
        assert saved.status_code == 200

        # Non-matching transcript must be rejected without any SOS event.
        rejected = client.post(
            f"/api/trips/{trip_id}/silent-sos",
            headers=headers,
            json={
                "transcript": "Please call the driver when you arrive",
                "lat": 12.9716,
                "lng": 77.5946,
                "silent_mode": True,
            },
        )
        assert rejected.status_code == 200
        rejected_body = rejected.json()
        assert rejected_body["triggered"] is False
        assert rejected_body["sos_level"] == 0
        events_after_reject = client.get(f"/api/trips/{trip_id}/events").json()
        assert not any(
            event["event_type"] == "silent_code_phrase_sos" for event in events_after_reject
        )

        # Partial phrase without the final word must not trigger.
        partial = client.post(
            f"/api/trips/{trip_id}/silent-sos",
            headers=headers,
            json={"transcript": "the blue elephant remembers", "silent_mode": True},
        )
        assert partial.status_code == 200
        assert partial.json()["triggered"] is False

        # Continuous transcript with different casing, punctuation and chatter triggers.
        matched = client.post(
            f"/api/trips/{trip_id}/silent-sos",
            headers=headers,
            json={
                "transcript": "Hey, can you THE BLUE... elephant, remembers RAIN? please",
                "lat": 12.972,
                "lng": 77.595,
                "silent_mode": True,
            },
        )
        assert matched.status_code == 200, matched.text
        assert matched.json() == {
            "triggered": True,
            "silent_ack": "Reminder noted.",
            "sos_level": 3,
        }

        events = client.get(f"/api/trips/{trip_id}/events").json()
        sos_events = [event for event in events if event["event_type"] == "silent_code_phrase_sos"]
        assert len(sos_events) == 1
        detail = json.loads(sos_events[0]["detail"])
        assert detail["sos_level"] == 3
        assert detail["severity"] == "critical"
        assert detail["silent_mode"] is True
        assert detail["lat"] == 12.972
        assert detail["lng"] == 77.595
        assert detail["matched"] is True
        assert "elephant" not in sos_events[0]["detail"].lower()

        # Missing/unknown trip payload handling.
        assert client.post(f"/api/trips/missing/silent-sos", headers=headers, json={"transcript": "the blue elephant remembers rain"}).status_code == 404
        assert client.post(f"/api/trips/{trip_id}/silent-sos", headers=headers, json={}).status_code == 422

        # Deleting account data also removes the stored hashed code phrase config.
        deleted = client.delete("/api/users/me/data", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["deleted_counts"]["code_phrase_configs"] == 1
        assert client.get("/api/users/me/code-phrase", headers=headers).status_code == 401


def test_default_phrase_triggers_level3_push_contact_dispatch_and_audit_log(monkeypatch, caplog):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    push_calls = []
    contact_calls = []
    original_push = main.dispatch_high_priority_alert_push
    original_contacts = main.dispatch_sos_notifications

    async def spy_push(device_tokens, alert_payload, solo_mode=False):
        push_calls.append(
            {"tokens": list(device_tokens), "alert": alert_payload, "solo_mode": solo_mode}
        )
        return await original_push(device_tokens, alert_payload, solo_mode=solo_mode)

    async def spy_contacts(contacts, message):
        contact_calls.append({"contacts": list(contacts), "message": message})
        return await original_contacts(contacts, message)

    monkeypatch.setattr(main, "dispatch_high_priority_alert_push", spy_push)
    monkeypatch.setattr(main, "dispatch_sos_notifications", spy_contacts)

    with TestClient(app) as client:
        user_id, headers = _register(client, "silentdefault")
        trip_id = _create_trip(client, headers, label="Default Phrase Trip")

        # Trusted contact with accepted consent and a registered device token.
        phone_suffix = uuid.uuid4().int % 900000000 + 100000000
        phone = f"+919{phone_suffix}"
        contact_res = client.post(
            "/api/contacts",
            headers=headers,
            json={"name": "Trusted Contact", "phone_e164": phone, "relationship": "Friend"},
        )
        assert contact_res.status_code == 200, contact_res.text
        invite_token = contact_res.json()["invite_token"]
        accepted = client.post(
            f"/api/contacts/invite/{invite_token}/respond",
            json={"action": "accept"},
        )
        assert accepted.status_code == 200
        device_token = f"ExponentPushToken[silent-{uuid.uuid4().hex[:12]}]"
        device_res = client.post(
            "/api/devices/register",
            headers=headers,
            json={"device_token": device_token, "platform": "android"},
        )
        assert device_res.status_code == 200, device_res.text

        with caplog.at_level(logging.INFO, logger="wayora.audit"):
            response = client.post(
                f"/api/trips/{trip_id}/silent-sos",
                headers=headers,
                json={
                    "transcript": "Um... remind me, to WATER the plants!!",
                    "lat": 12.9716,
                    "lng": 77.5946,
                    "silent_mode": True,
                },
            )

        assert response.status_code == 200, response.text
        assert response.json() == {
            "triggered": True,
            "silent_ack": "Reminder noted.",
            "sos_level": 3,
        }

        # Structured security audit log line.
        audit_logs = [record.getMessage() for record in caplog.records if record.name == "wayora.audit"]
        assert any(
            "event=silent_code_phrase_sos" in message
            and f"trip_id={trip_id}" in message
            and "sos_level=3" in message
            for message in audit_logs
        )

        # Level-3 FCM push adapter triggered with high-priority payload and the device token.
        assert len(push_calls) == 1
        assert len(push_calls[0]["tokens"]) == 1
        assert push_calls[0]["tokens"][0].device_token == device_token
        push_alert = push_calls[0]["alert"]
        assert push_alert["risk_level"] == "high"
        assert push_alert["sos_level"] == 3
        assert push_alert["type"] == "silent_code_phrase_sos"
        assert push_alert["trip_id"] == trip_id

        # Trusted-contact dispatch adapter triggered with trip + location details.
        assert len(contact_calls) == 1
        assert len(contact_calls[0]["contacts"]) == 1
        assert contact_calls[0]["contacts"][0].phone_e164 == phone
        assert trip_id in contact_calls[0]["message"]
        assert "silent sos" in contact_calls[0]["message"].lower()
        assert "12.971600" in contact_calls[0]["message"]

        # DB audit event persisted with no raw transcript leakage.
        events = client.get(f"/api/trips/{trip_id}/events").json()
        sos_events = [event for event in events if event["event_type"] == "silent_code_phrase_sos"]
        assert len(sos_events) == 1
        detail = json.loads(sos_events[0]["detail"])
        assert detail["sos_level"] == 3
        assert detail["silent_mode"] is True
        assert "water the plants" not in sos_events[0]["detail"].lower()

        # Data deletion removes trips, contacts, tokens, and audit data for the account.
        deleted = client.delete("/api/users/me/data", headers=headers)
        assert deleted.status_code == 200
        counts = deleted.json()["deleted_counts"]
        assert counts["trips"] == 1
        assert counts["device_tokens"] == 1
        assert counts["trusted_contacts"] == 1
        assert counts["code_phrase_configs"] == 0


def test_code_phrase_normalizer_and_matcher_helpers():
    assert normalize_code_phrase("  Remind, me... to WATER the plants! ") == "remind me to water the plants"
    assert transcript_matches_code_phrase("Can you Remind me to water the plants?", None) is True
    assert transcript_matches_code_phrase("Please remind me to water", None) is False
    # Authenticated user isolation: someone else's phrase config never matches this scope.
    assert transcript_matches_code_phrase("the blue elephant remembers rain", None) is False
