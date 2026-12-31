import base64
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import evidence
from app.config import settings
from app.db import RESOLVED_DATABASE_URL
from app.main import app
from app.ocr import analyze_plate_text, extract_plate_candidates, normalize_plate
from app.schemas import Coordinate


@pytest.fixture(autouse=True)
def _isolated_evidence_vault(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "VAULT_DIR", tmp_path / "evidence_vault")
    monkeypatch.setattr(settings, "wayora_evidence_key", "unit-test-evidence-key-for-wayora")


def _fake_route(distance_m: float = 2400.0, duration_s: float = 420.0):
    async def fake_route(origin: Coordinate, destination: Coordinate):
        return {
            "geometry": [origin, destination],
            "distance_m": distance_m,
            "duration_s": duration_s,
        }

    return fake_route


def _create_trip(client: TestClient, headers: dict | None = None, label: str = "Test Trip") -> str:
    response = client.post(
        "/api/trips",
        headers=headers or {},
        json={
            "origin": {"lat": 12.9716, "lng": 77.5946},
            "destination": {"lat": 12.9816, "lng": 77.6046},
            "destination_label": label,
            "solo_mode": True,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["trip_id"]


def _sqlite_path() -> str:
    if not RESOLVED_DATABASE_URL.startswith("sqlite"):
        pytest.skip("TTL row mutation helper requires the default SQLite test database")
    return RESOLVED_DATABASE_URL.replace("sqlite+aiosqlite:///", "", 1)


def _force_expire_chunk(chunk_id: str, *, days_ago: int = 1) -> None:
    expired_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    conn = sqlite3.connect(_sqlite_path(), timeout=15)
    try:
        conn.execute(
            "UPDATE audio_evidence_chunks SET expires_at = ? WHERE chunk_id = ?",
            (expired_at.strftime("%Y-%m-%d %H:%M:%S.%f"), chunk_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_indian_plate_normalization_and_ocr_confusion():
    standard = normalize_plate("KA-06-AB-1234")
    assert standard is not None
    assert standard["normalized_plate"] == "KA-06-AB-1234"
    assert standard["format"] == "standard"
    assert standard["state_code"] == "KA"
    assert standard["state_name"] == "Karnataka"

    spaced = normalize_plate("ka 01 mh 9999")
    assert spaced is not None
    assert spaced["normalized_plate"] == "KA-01-MH-9999"

    compact = normalize_plate("KA01AB1234")
    assert compact is not None
    assert compact["normalized_plate"] == "KA-01-AB-1234"

    bh = normalize_plate("24-bh-1234-aa")
    assert bh is not None
    assert bh["normalized_plate"] == "24-BH-1234-AA"
    assert bh["format"] == "bharat_series"
    assert bh["state_code"] == "BH"

    # Position-aware OCR confusion: O -> 0 in the district digits.
    confused = normalize_plate("KAO6AB1234")
    assert confused is not None
    assert confused["normalized_plate"] == "KA-06-AB-1234"

    assert normalize_plate("99-BH-1234-AA") is None  # BH year outside 20-39
    assert normalize_plate("ZZ-01-AB-1234") is None  # invalid state code
    assert normalize_plate("not a plate") is None

    noisy = extract_plate_candidates("Vehicle No: KA 01 MH 9999 parked near gate")
    assert noisy and noisy[0]["normalized_plate"] == "KA-01-MH-9999"
    analyzed = analyze_plate_text("plate 24 BH 1234 AA")
    assert analyzed["valid"] is True
    assert analyzed["plate"] == "24-BH-1234-AA"
    assert analyzed["candidates"] == ["24-BH-1234-AA"]


def test_plate_ocr_endpoint_text_image_base64_and_trip_binding(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    with TestClient(app) as client:
        trip_id = _create_trip(client)

        text_res = client.post(
            "/api/ocr/plate",
            json={"text": "Vehicle plate KA 06 AB 1234 visible", "trip_id": trip_id},
        )
        assert text_res.status_code == 200
        body = text_res.json()
        assert body["valid"] is True
        assert body["normalized_plate"] == "KA-06-AB-1234"
        assert body["plate"] == "KA-06-AB-1234"
        assert body["format"] == "standard"
        assert body["state_code"] == "KA"
        assert body["state_name"] == "Karnataka"
        assert body["used_ocr"] is False
        assert body["trip_binding"]["bound"] is True
        assert body["trip_binding"]["trip_id"] == trip_id
        assert body["trip_binding"]["vehicle_plate"] == "KA-06-AB-1234"
        assert client.get(f"/api/trips/{trip_id}").json()["vehicle_plate"] == "KA-06-AB-1234"
        events = client.get(f"/api/trips/{trip_id}/events").json()
        assert any(event["event_type"] == "vehicle_plate_bound" for event in events)

        # Invalid plate returns HTTP 200 with valid=false and does not overwrite the binding.
        invalid_res = client.post(
            "/api/ocr/plate",
            json={"text": "no registration here", "trip_id": trip_id},
        )
        assert invalid_res.status_code == 200
        invalid_body = invalid_res.json()
        assert invalid_body["valid"] is False
        assert invalid_body["normalized_plate"] is None
        assert invalid_body["trip_binding"] is None
        assert client.get(f"/api/trips/{trip_id}").json()["vehicle_plate"] == "KA-06-AB-1234"

        # Multipart image upload uses the deterministic readable-byte fallback when
        # Tesseract/Pillow cannot decode or OCR the simulated camera frame.
        image_bytes = b"\xff\xd8\xff\xe0jpeg-frame KA 01 MH 9999 tail\xff\xd9"
        upload_res = client.post(
            "/api/ocr/plate",
            files={"file": ("plate.jpg", image_bytes, "image/jpeg")},
            data={"trip_id": trip_id},
        )
        assert upload_res.status_code == 200
        upload_body = upload_res.json()
        assert upload_body["valid"] is True
        assert upload_body["normalized_plate"] == "KA-01-MH-9999"
        assert upload_body["fallback_used"] is True
        assert upload_body["trip_binding"]["bound"] is True
        assert client.get(f"/api/trips/{trip_id}").json()["vehicle_plate"] == "KA-01-MH-9999"

        # JSON base64 / Bharat-series payload.
        image_b64 = base64.b64encode(b"BH-series 24-BH-1234-AA").decode("ascii")
        b64_res = client.post(
            "/api/ocr/plate",
            json={"image_base64": f"data:image/jpeg;base64,{image_b64}", "trip_id": trip_id},
        )
        assert b64_res.status_code == 200
        b64_body = b64_res.json()
        assert b64_body["valid"] is True
        assert b64_body["normalized_plate"] == "24-BH-1234-AA"
        assert b64_body["format"] == "bharat_series"
        assert b64_body["state_name"] == "Bharat Series (BH)"

        # Dedicated manual binding endpoint and validation.
        manual = client.post(f"/api/trips/{trip_id}/vehicle-plate", json={"plate": "ka01ab1234"})
        assert manual.status_code == 200
        assert manual.json()["normalized_plate"] == "KA-01-AB-1234"
        assert (
            client.post(f"/api/trips/{trip_id}/vehicle-plate", json={"plate": "bad"}).status_code
            == 422
        )

        assert client.post("/api/ocr/plate", json={}).status_code == 422
        assert (
            client.post("/api/ocr/plate", json={"text": "KA-06-AB-1234", "trip_id": "missing"}).status_code
            == 404
        )

        assert client.post(f"/api/trips/{trip_id}/complete").status_code == 200
        completed_res = client.post(
            "/api/ocr/plate",
            json={"text": "KA-06-AB-1234", "trip_id": trip_id},
        )
        assert completed_res.status_code == 409


def test_audio_evidence_encrypted_upload_checksum_and_crypto_fallback(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    audio_bytes = b"WAYORA-AMBIENT-AUDIO-CHUNK-" + uuid.uuid4().bytes
    with TestClient(app) as client:
        trip_id = _create_trip(client)
        res = client.post(
            f"/api/trips/{trip_id}/audio-chunks",
            files={"file": ("ambient-15s.m4a", audio_bytes, "audio/m4a")},
            data={"duration_ms": "15000"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        chunk_id = body["chunk_id"]
        assert chunk_id.startswith("evc-")
        assert body["trip_id"] == trip_id
        assert body["sequence_num"] == 1
        assert body["duration_ms"] == 15000
        assert body["sha256_checksum"] == hashlib.sha256(audio_bytes).hexdigest()
        assert body["stored"] is True
        assert body["encrypted"] is True
        assert body["ttl_days"] == 7
        created_at = datetime.fromisoformat(body["created_at"])
        expires_at = datetime.fromisoformat(body["expires_at"])
        assert expires_at - created_at == timedelta(days=7)

        vault_path = evidence.chunk_file_path(chunk_id)
        assert vault_path.exists()
        raw_encrypted = vault_path.read_bytes()
        assert raw_encrypted.startswith((b"WYEF1:", b"WYEF2:"))
        assert audio_bytes not in raw_encrypted
        decrypted = evidence.decrypt_bytes(raw_encrypted)
        assert decrypted == audio_bytes
        assert evidence.sha256_checksum(decrypted) == body["sha256_checksum"]

        # JSON base64 upload auto-increments the sequence number.
        second_audio = b"WAYORA-AMBIENT-AUDIO-CHUNK-SECOND-" + uuid.uuid4().bytes
        second = client.post(
            f"/api/trips/{trip_id}/audio-chunks",
            json={
                "audio_base64": base64.b64encode(second_audio).decode("ascii"),
                "duration_ms": 15000,
            },
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["sequence_num"] == 2
        assert evidence.decrypt_bytes(evidence.chunk_file_path(second_body["chunk_id"]).read_bytes()) == second_audio

        # Explicit invalid/missing inputs and unknown trip.
        assert client.post(f"/api/trips/missing/audio-chunks", files={"file": ("a.m4a", b"abc", "audio/m4a")}).status_code == 404
        assert client.post(f"/api/trips/{trip_id}/audio-chunks", json={"audio_base64": ""}).status_code == 422
        assert client.post(f"/api/trips/{trip_id}/audio-chunks", json={}).status_code == 422

    # Dependency-free HMAC-SHA256 stream fallback round-trip and authentication.
    fallback_blob = evidence.encrypt_bytes_fallback(audio_bytes)
    assert fallback_blob.startswith(b"WYEF2:")
    assert evidence.decrypt_bytes_fallback(fallback_blob) == audio_bytes
    assert evidence.decrypt_bytes(fallback_blob) == audio_bytes
    tampered = fallback_blob[:-4] + b"AAAA"
    with pytest.raises(ValueError):
        evidence.decrypt_bytes_fallback(tampered)

    with monkeypatch.context() as context:
        context.setattr(evidence, "HAS_CRYPTOGRAPHY", False)
        encrypted_without_cryptography = evidence.encrypt_bytes(audio_bytes)
        assert encrypted_without_cryptography.startswith(b"WYEF2:")
        assert evidence.decrypt_bytes(encrypted_without_cryptography) == audio_bytes

    # Ephemeral dev key auto-generation when WAYORA_EVIDENCE_KEY is unset.
    monkeypatch.setattr(settings, "wayora_evidence_key", "")
    assert evidence.using_ephemeral_key() is True
    ephemeral_blob = evidence.encrypt_bytes(audio_bytes)
    assert ephemeral_blob.startswith((b"WYEF1:", b"WYEF2:"))
    assert evidence.decrypt_bytes(ephemeral_blob) == audio_bytes


def test_audio_evidence_ttl_purge_endpoint_completion_and_startup(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    with TestClient(app) as client:
        trip_id = _create_trip(client)

        def upload(payload: bytes) -> dict:
            response = client.post(
                f"/api/trips/{trip_id}/audio-chunks",
                files={"file": ("chunk.m4a", payload, "audio/m4a")},
            )
            assert response.status_code == 200, response.text
            return response.json()

        expired = upload(b"expired-chunk-" + uuid.uuid4().bytes)
        active = upload(b"active-chunk-" + uuid.uuid4().bytes)
        assert expired["sequence_num"] == 1
        assert active["sequence_num"] == 2
        expired_path = evidence.chunk_file_path(expired["chunk_id"])
        active_path = evidence.chunk_file_path(active["chunk_id"])
        assert expired_path.exists() and active_path.exists()
        _force_expire_chunk(expired["chunk_id"])

        purge_res = client.post("/api/evidence/purge-expired")
        assert purge_res.status_code == 200
        purge_body = purge_res.json()
        assert purge_body["purged"] is True
        assert purge_body["ttl_days"] == 7
        assert purge_body["deleted_chunks"] >= 1
        assert expired["chunk_id"] in purge_body["purged_chunk_ids"]
        assert not expired_path.exists()
        assert active_path.exists()

        # Trip completion performs another automatic TTL purge.
        _force_expire_chunk(active["chunk_id"])
        complete_res = client.post(f"/api/trips/{trip_id}/complete")
        assert complete_res.status_code == 200
        assert complete_res.json()["status"] == "completed"
        assert not active_path.exists()

        # Application startup (FastAPI lifespan) purges chunks expired while offline.
        second_trip = _create_trip(client, label="Startup Purge Trip")
        startup_chunk_res = client.post(
            f"/api/trips/{second_trip}/audio-chunks",
            files={"file": ("chunk.m4a", b"startup-expired-" + uuid.uuid4().bytes, "audio/m4a")},
        )
        assert startup_chunk_res.status_code == 200
        startup_chunk = startup_chunk_res.json()
        startup_path = evidence.chunk_file_path(startup_chunk["chunk_id"])
        assert startup_path.exists()
        _force_expire_chunk(startup_chunk["chunk_id"])

    # Entering a fresh lifespan/startup runs the automatic purge.
    with TestClient(app) as restarted_client:
        assert restarted_client.get("/health").status_code == 200
    assert not startup_path.exists()


def test_delete_user_data_removes_encrypted_audio_chunks(monkeypatch):
    monkeypatch.setattr("app.main.get_route", _fake_route())
    suffix = uuid.uuid4().hex[:10]
    email = f"audio-delete-{suffix}@wayora.test"
    with TestClient(app) as client:
        registered = client.post(
            "/api/auth/register",
            json={"email": email, "full_name": "Audio Delete", "password": "Password123!"},
        )
        assert registered.status_code == 200
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        trip_id = _create_trip(client, headers=headers, label="Audio Delete Trip")
        upload = client.post(
            f"/api/trips/{trip_id}/audio-chunks",
            headers=headers,
            files={"file": ("chunk.m4a", b"delete-me-audio-" + uuid.uuid4().bytes, "audio/m4a")},
        )
        assert upload.status_code == 200
        chunk_id = upload.json()["chunk_id"]
        chunk_path = evidence.chunk_file_path(chunk_id)
        assert chunk_path.exists()

        deleted = client.delete("/api/users/me/data", headers=headers)
        assert deleted.status_code == 200
        counts = deleted.json()["deleted_counts"]
        assert counts["audio_chunks"] == 1
        assert counts["trips"] == 1
        assert not chunk_path.exists()
        assert client.get(f"/api/trips/{trip_id}", headers=headers).status_code == 401


def test_gitignore_excludes_evidence_vault_and_runtime_artifacts():
    gitignore = (Path(__file__).resolve().parents[2] / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("backend/evidence_vault/", ".env", "*.db", "node_modules/", ".expo/"):
        assert pattern in gitignore
