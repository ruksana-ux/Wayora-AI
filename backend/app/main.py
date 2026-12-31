import base64, binascii, json, time, uuid, logging
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, select
from .config import settings
from .db import init_db, get_db, SessionLocal, User, Trip, TrustedContact, TripShare, AuditEvent, DeviceToken, CodePhraseConfig
from .auth import hash_password, verify_password, create_access_token, get_optional_user, get_current_user, assert_owner
from .schemas import (
    UserRegister,
    UserLogin,
    TripCreate,
    GPSPoint,
    ContactCreate,
    ContactInviteResponse,
    TripShareRequest,
    SOSRequest,
    DeterrentCallRequest,
    SimulationRequest,
    CopilotRequest,
    Coordinate,
    DeviceRegisterRequest,
    DeviceRegisterResponse,
    FallbackEventSync,
    VehiclePlateBindRequest,
    CodePhraseUpdateRequest,
    SilentSOSRequest,
)
from .ocr import normalize_plate, recognize_plate
from .code_phrase import (
    DEFAULT_CODE_PHRASE,
    DEFAULT_CODE_PHRASE_NORMALIZED,
    CodePhraseRecord,
    build_code_phrase_record,
    default_word_count,
    transcript_matches_code_phrase,
    validate_code_phrase,
)
from .evidence import (
    EVIDENCE_TTL_DAYS,
    DEFAULT_CHUNK_DURATION_MS,
    MAX_CHUNK_BYTES,
    delete_chunks_for_trips,
    purge_expired_chunks,
    serialize_chunk,
    store_audio_chunk,
    unlink_evidence_paths,
)
from .routing import get_route, generate_simulation_points
from .geo import distance_to_route_m, haversine_m
from .risk import assess_point
from .alerts import (
    notify_contact,
    enrich_alert_payload,
    dispatch_sos_notifications,
    dispatch_high_priority_alert_push,
)
from .push import is_high_priority_risk, normalize_risk_level, summarize_push_result, mask_token
from .copilot import generate_copilot_guidance
from .places import nearby_police, nearby_safe_havens, get_emergency_numbers
from .ride_adapters import get_ride_adapter, list_supported_platforms
from .ml_anomaly import analyze_kinematic_anomaly
from .metrics import metrics
from .fare_audit import build_fare_audit_receipt, normalize_vehicle_type

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    try:
        async with SessionLocal() as session:
            purged = await purge_expired_chunks(session)
            if purged["deleted_chunks"]:
                audit_logger.info(
                    "event=evidence_startup_purge deleted_chunks=%s",
                    purged["deleted_chunks"],
                )
    except Exception:
        audit_logger.exception("Evidence startup purge failed")
    yield

app = FastAPI(title="Wayora AI API", version="0.1.0",
              description="Development foundation for consent-based trip safety monitoring.",
              lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in settings.frontend_origins.split(",")],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
connections: dict[str, set[WebSocket]] = {}
last_point: dict[str, tuple[float, float, datetime]] = {}
deviation_counts: dict[str, int] = {}
trip_distance_m: dict[str, float] = {}
last_push_state: dict[str, tuple[str, datetime]] = {}
trip_telemetry_history: dict[str, deque] = {}
TELEMETRY_HISTORY_MAXLEN = 30
PUSH_COOLDOWN_SECONDS = 60

audit_logger = logging.getLogger("wayora.audit")

@app.get("/health")
async def health():
    return {"status":"ok", "service":"Wayora AI", "environment":settings.app_env, "auth_required": settings.require_auth}

@app.get("/api/metrics")
async def get_metrics():
    """Live in-memory observability snapshot (latency percentiles, WS, trips, alerts)."""
    return metrics.snapshot()

@app.post("/api/auth/register")
async def register(body: UserRegister, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, "An account with this email already exists")
    user = User(id=str(uuid.uuid4()), email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    await db.commit()
    audit_logger.info("event=auth_register user_id=%s", user.id)
    token = create_access_token(user.id, user.email)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "full_name": user.full_name}}

@app.post("/api/auth/login")
async def login(body: UserLogin, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        audit_logger.warning("event=auth_login_failed email=%s", email)
        raise HTTPException(401, "Invalid email or password")
    audit_logger.info("event=auth_login user_id=%s", user.id)
    token = create_access_token(user.id, user.email)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "full_name": user.full_name}}

@app.get("/api/auth/me")
async def me(current_user: User = Depends(get_current_user)):
    return {"id": current_user.id, "email": current_user.email, "full_name": current_user.full_name}


def _code_phrase_scope(owner_id: str | None):
    if owner_id is None:
        return CodePhraseConfig.owner_id.is_(None)
    return CodePhraseConfig.owner_id == owner_id


async def _get_code_phrase_config(db: AsyncSession, owner_id: str | None) -> CodePhraseConfig | None:
    stmt = select(CodePhraseConfig).where(_code_phrase_scope(owner_id))
    return (await db.execute(stmt)).scalars().first()


def _serialize_code_phrase_config(config: CodePhraseConfig | None) -> dict:
    if config is None:
        return {
            "configured": False,
            "is_default": True,
            "word_count": default_word_count(),
            "updated_at": None,
            "default_phrase": DEFAULT_CODE_PHRASE,
        }
    return {
        "configured": True,
        "is_default": False,
        "word_count": config.word_count,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        "default_phrase": DEFAULT_CODE_PHRASE,
    }


@app.get("/api/users/me/code-phrase")
async def get_code_phrase(
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    owner_id = current_user.id if current_user else None
    config = await _get_code_phrase_config(db, owner_id)
    return {
        **_serialize_code_phrase_config(config),
        "scope": "authenticated_user" if current_user else "anonymous",
    }


@app.post("/api/users/me/code-phrase")
async def set_code_phrase(
    body: CodePhraseUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Store a hashed discreet voice SOS code phrase for the caller's scope."""
    try:
        normalized = validate_code_phrase(body.code_phrase)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    owner_id = current_user.id if current_user else None
    record = build_code_phrase_record(normalized)
    now = datetime.now(timezone.utc)
    config = await _get_code_phrase_config(db, owner_id)
    if config is None:
        config = CodePhraseConfig(
            owner_id=owner_id,
            phrase_hash=record.phrase_hash,
            phrase_salt=record.salt,
            word_count=record.word_count,
            updated_at=now,
        )
        db.add(config)
    else:
        config.phrase_hash = record.phrase_hash
        config.phrase_salt = record.salt
        config.word_count = record.word_count
        config.updated_at = now
    await db.commit()
    await db.refresh(config)
    audit_logger.info(
        "event=code_phrase_updated user_id=%s words=%s is_default=%s",
        owner_id,
        record.word_count,
        normalized == DEFAULT_CODE_PHRASE_NORMALIZED,
    )
    return {
        "configured": True,
        "is_default": normalized == DEFAULT_CODE_PHRASE_NORMALIZED,
        "word_count": record.word_count,
        "updated_at": config.updated_at.isoformat() if config.updated_at else now.isoformat(),
        "default_phrase": DEFAULT_CODE_PHRASE,
        "message": "Discreet code phrase saved.",
    }

@app.post("/api/devices/register", response_model=DeviceRegisterResponse)
async def register_device(
    body: DeviceRegisterRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    token_value = body.device_token.strip()
    if not token_value:
        raise HTTPException(422, "device_token must not be empty")
    existing = (
        await db.execute(select(DeviceToken).where(DeviceToken.device_token == token_value))
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if existing:
        if current_user and existing.user_id not in (None, current_user.id):
            raise HTTPException(403, "This device token is registered to another account")
        if current_user:
            existing.user_id = current_user.id
        elif body.user_id is not None:
            existing.user_id = body.user_id.strip() or None
        existing.platform = body.platform
        existing.updated_at = now
        device = existing
    else:
        device = DeviceToken(
            user_id=current_user.id if current_user else ((body.user_id or "").strip() or None),
            device_token=token_value,
            platform=body.platform,
            updated_at=now,
        )
        db.add(device)
    await db.commit()
    await db.refresh(device)
    audit_logger.info(
        "event=device_token_registered device_id=%s platform=%s user_id=%s",
        device.id,
        device.platform,
        device.user_id,
    )
    return DeviceRegisterResponse(
        registered=True,
        id=device.id,
        user_id=device.user_id,
        platform=device.platform,
        device_token_preview=mask_token(device.device_token),
        updated_at=device.updated_at,
        message="Device push token registered.",
    )


async def get_device_tokens_for_owner(db: AsyncSession, owner_id: str | None) -> list[DeviceToken]:
    if owner_id:
        stmt = select(DeviceToken).where(DeviceToken.user_id == owner_id)
    else:
        stmt = select(DeviceToken).where(DeviceToken.user_id.is_(None))
    return list((await db.execute(stmt)).scalars().all())


async def maybe_dispatch_trip_alert_push(
    db: AsyncSession,
    trip: Trip,
    alert: dict,
    *,
    force: bool = False,
) -> dict | None:
    if not is_high_priority_risk(alert.get("risk_level"), alert.get("risk_score")):
        return None
    tokens = await get_device_tokens_for_owner(db, trip.owner_id)
    if not tokens:
        return None
    risk_level = normalize_risk_level(alert.get("risk_level"), alert.get("risk_score"))
    level = {"low": 1, "medium": 2, "high": 3}[risk_level]
    now = datetime.now(timezone.utc)
    previous = last_push_state.get(trip.id)
    if previous and not force:
        previous_level, previous_at = previous
        same_or_lower = level <= {"low": 1, "medium": 2, "high": 3}[previous_level]
        if now - previous_at < timedelta(seconds=PUSH_COOLDOWN_SECONDS) and same_or_lower:
            return {
                "provider": "fcm",
                "mode": "throttled",
                "configured": False,
                "sent": 0,
                "attempted": 0,
                "verified_delivery": False,
                "verified_deliveries": 0,
                "total_tokens": len(tokens),
                "detail": "High-priority push throttled: same or lower alert level within cooldown.",
                "outcomes": [],
            }
    result = await dispatch_high_priority_alert_push(tokens, alert, solo_mode=trip.solo_mode)
    last_push_state[trip.id] = (risk_level, now)
    return result


async def broadcast(trip_id: str, payload: dict):
    for ws in list(connections.get(trip_id, set())):
        try: await ws.send_json(payload)
        except Exception: connections[trip_id].discard(ws)

@app.post("/api/trips")
async def create_trip(body: TripCreate, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    try:
        route = await get_route(body.origin, body.destination)
    except Exception as exc:
        raise HTTPException(502, f"Routing provider unavailable: {exc}")
    trip_id = str(uuid.uuid4())
    trip = Trip(id=trip_id, owner_id=current_user.id if current_user else None,
                origin_lat=body.origin.lat, origin_lng=body.origin.lng,
                destination_lat=body.destination.lat, destination_lng=body.destination.lng,
                destination_label=body.destination_label, route_json=json.dumps([p.model_dump() for p in route["geometry"]]),
                route_distance_m=route["distance_m"], route_duration_s=route["duration_s"], solo_mode=body.solo_mode)
    db.add(trip)
    db.add(AuditEvent(trip_id=trip_id, event_type="trip_started", detail=f"Trip started to {body.destination_label}"))
    await db.commit()
    metrics.record_trip_started(trip_id)
    return {"trip_id":trip_id, "status":"active", "destination_label":body.destination_label, "solo_mode":body.solo_mode,
            "route_distance_m":route["distance_m"],
            "route_duration_s":route["duration_s"], "route_geometry":[p.model_dump() for p in route["geometry"]],
            "message":"Trip created. Keep location sharing enabled and verify route changes."}

@app.get("/api/trips/{trip_id}")
async def get_trip(trip_id: str, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    return {
        "trip_id": trip.id,
        "status": trip.status,
        "destination_label": trip.destination_label,
        "solo_mode": trip.solo_mode,
        "route_distance_m": trip.route_distance_m,
        "route_duration_s": trip.route_duration_s,
        "route_geometry": json.loads(trip.route_json),
        "vehicle_plate": trip.vehicle_plate,
        "message": "Trip loaded.",
    }

def _decode_base64_bytes(value: str) -> bytes:
    raw = value.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    raw = "".join(raw.split())
    if not raw:
        raise ValueError("Empty base64 payload")
    padding = "=" * (-len(raw) % 4)
    try:
        data = base64.b64decode(raw + padding, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 payload") from exc
    if not data:
        raise ValueError("Empty base64 payload")
    return data


async def _parse_ocr_request(request: Request) -> tuple[bytes | None, str | None, str | None]:
    content_type = (request.headers.get("content-type") or "").lower()
    trip_id = request.query_params.get("trip_id")
    image_bytes: bytes | None = None
    text: str | None = None
    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        try:
            form = await request.form()
        except Exception as exc:
            raise HTTPException(422, f"Invalid form payload: {exc}")
        raw_trip = form.get("trip_id")
        if isinstance(raw_trip, str) and raw_trip.strip():
            trip_id = raw_trip.strip()
        raw_text = form.get("text") or form.get("raw_text") or form.get("plate_text")
        if isinstance(raw_text, str) and raw_text.strip():
            text = raw_text.strip()
        for field_name in ("file", "image", "plate_image", "photo"):
            val = form.get(field_name)
            if hasattr(val, "read"):
                data = await val.read()
                if data:
                    image_bytes = data
                    break
            elif isinstance(val, str) and val.strip() and field_name != "file":
                image_bytes = _decode_base64_bytes(val)
                break
        if image_bytes is None:
            for key in ("image_base64", "base64", "image_data"):
                val = form.get(key)
                if isinstance(val, str) and val.strip():
                    image_bytes = _decode_base64_bytes(val)
                    break
    else:
        raw = await request.body()
        stripped = raw.strip()
        if "application/json" in content_type or (not content_type and stripped.startswith(b"{")):
            if stripped:
                try:
                    payload = json.loads(raw)
                except Exception:
                    raise HTTPException(422, "Invalid JSON payload")
                if not isinstance(payload, dict):
                    raise HTTPException(422, "JSON payload must be an object")
                raw_trip = payload.get("trip_id")
                if raw_trip is not None and str(raw_trip).strip():
                    trip_id = str(raw_trip).strip()
                raw_text = payload.get("text") or payload.get("raw_text") or payload.get("plate_text")
                if isinstance(raw_text, str) and raw_text.strip():
                    text = raw_text.strip()
                for key in ("image_base64", "base64", "image_data", "image"):
                    val = payload.get(key)
                    if isinstance(val, str) and val.strip():
                        image_bytes = _decode_base64_bytes(val)
                        break
        elif "text/plain" in content_type:
            text = raw.decode("utf-8", errors="ignore").strip() or None
        elif raw:
            image_bytes = raw
    if trip_id is not None:
        trip_id = str(trip_id).strip() or None
    return image_bytes, text, trip_id


@app.post("/api/ocr/plate")
async def ocr_plate(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    try:
        image_bytes, text, trip_id = await _parse_ocr_request(request)
        if not image_bytes and not text:
            raise HTTPException(422, "Provide a plate image upload, base64 image, or text payload.")
        trip = None
        if trip_id:
            trip = await db.get(Trip, trip_id)
            if not trip:
                raise HTTPException(404, "Trip not found")
            assert_owner(trip.owner_id, current_user)
        result = recognize_plate(image_bytes=image_bytes, text=text)
        result["trip_binding"] = None
        if result.get("valid") and trip is not None:
            if trip.status != "active":
                raise HTTPException(409, "Vehicle plate can only be bound to an active trip")
            plate = result["normalized_plate"]
            trip.vehicle_plate = plate
            db.add(
                AuditEvent(
                    trip_id=trip.id,
                    event_type="vehicle_plate_bound",
                    detail=json.dumps(
                        {
                            "vehicle_plate": plate,
                            "format": result.get("format"),
                            "state_code": result.get("state_code"),
                            "engine": result.get("engine"),
                        }
                    ),
                )
            )
            await db.commit()
            result["trip_binding"] = {
                "bound": True,
                "trip_id": trip.id,
                "vehicle_plate": plate,
                "bound_at": datetime.now(timezone.utc).isoformat(),
            }
        return result
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/api/trips/{trip_id}/vehicle-plate")
async def bind_vehicle_plate(
    trip_id: str,
    body: VehiclePlateBindRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    if trip.status != "active":
        raise HTTPException(409, "Vehicle plate can only be bound to an active trip")
    details = normalize_plate(body.plate)
    if not details:
        raise HTTPException(422, "Invalid Indian vehicle registration number")
    plate = details["normalized_plate"]
    trip.vehicle_plate = plate
    db.add(
        AuditEvent(
            trip_id=trip_id,
            event_type="vehicle_plate_bound",
            detail=json.dumps(
                {
                    "vehicle_plate": plate,
                    "format": details.get("format"),
                    "state_code": details.get("state_code"),
                    "engine": "manual_bind",
                }
            ),
        )
    )
    await db.commit()
    return {
        "bound": True,
        "trip_id": trip_id,
        "vehicle_plate": plate,
        "normalized_plate": plate,
        "plate": plate,
        "format": details["format"],
        "state_code": details["state_code"],
        "state_name": details["state_name"],
        "message": "Vehicle plate bound to active trip.",
    }


@app.get("/api/trips/{trip_id}/fare-audit")
async def get_trip_fare_audit(
    trip_id: str,
    vehicle_type: str = "auto",
    actual_fare: float | None = None,
    actual_distance_m: float | None = None,
    actual_duration_s: float | None = None,
    traffic_congestion_ratio: float | None = None,
    documented_diversion: bool = False,
    waiting_minutes: float = 0.0,
    tolls_and_fees_inr: float = 0.0,
    hour: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Return a traffic-aware, tamper-evident Trip Fare & Route Audit Receipt."""
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    try:
        normalize_vehicle_type(vehicle_type)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if actual_fare is not None and actual_fare < 0:
        raise HTTPException(422, "actual_fare must be non-negative")
    if actual_distance_m is not None and actual_distance_m < 0:
        raise HTTPException(422, "actual_distance_m must be non-negative")
    if actual_duration_s is not None and actual_duration_s < 0:
        raise HTTPException(422, "actual_duration_s must be non-negative")
    if traffic_congestion_ratio is not None and traffic_congestion_ratio < 1.0:
        raise HTTPException(422, "traffic_congestion_ratio must be >= 1.0")
    if waiting_minutes < 0:
        raise HTTPException(422, "waiting_minutes must be non-negative")
    if tolls_and_fees_inr < 0:
        raise HTTPException(422, "tolls_and_fees_inr must be non-negative")
    if hour is not None and not 0 <= hour <= 23:
        raise HTTPException(422, "hour must be an IST hour between 0 and 23")

    history = trip_telemetry_history.get(trip_id)
    history_points = list(history) if history else []

    if actual_distance_m is None:
        tracked = trip_distance_m.get(trip_id)
        if tracked is not None and tracked > 0:
            actual_distance_m = tracked
            distance_source = "live_trip_tracking"
        else:
            actual_distance_m = trip.route_distance_m
            distance_source = "planned_route_fallback"
    else:
        distance_source = "request_override"

    if actual_duration_s is not None:
        duration_source = "request_override"
    elif traffic_congestion_ratio is not None:
        actual_duration_s = (trip.route_duration_s or 0.0) * traffic_congestion_ratio
        duration_source = "traffic_ratio_estimate"
    else:
        span_s = 0.0
        if len(history_points) >= 2:
            try:
                span_s = (
                    history_points[-1]["recorded_at"] - history_points[0]["recorded_at"]
                ).total_seconds()
            except Exception:
                span_s = 0.0
        if span_s > 0:
            actual_duration_s = span_s
            duration_source = "live_telemetry_span"
        else:
            actual_duration_s = trip.route_duration_s or 0.0
            duration_source = "planned_route_fallback"

    receipt = build_fare_audit_receipt(
        trip_id=trip.id,
        planned_distance_m=trip.route_distance_m or 0.0,
        planned_duration_s=trip.route_duration_s or 0.0,
        vehicle_type=vehicle_type,
        actual_distance_m=actual_distance_m,
        actual_duration_s=actual_duration_s,
        actual_fare_inr=actual_fare,
        traffic_congestion_ratio=traffic_congestion_ratio,
        documented_diversion=documented_diversion,
        waiting_minutes=waiting_minutes,
        tolls_and_fees_inr=tolls_and_fees_inr,
        hour_ist=hour,
        destination_label=trip.destination_label,
        origin={"lat": trip.origin_lat, "lng": trip.origin_lng},
        destination={"lat": trip.destination_lat, "lng": trip.destination_lng},
        trip_status=trip.status,
        distance_source=distance_source,
        duration_source=duration_source,
        telemetry_point_count=len(history_points),
    )
    return receipt


@app.post("/api/trips/{trip_id}/complete")
async def complete_trip(trip_id: str, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    if trip.status != "completed":
        trip.status = "completed"
        db.add(AuditEvent(trip_id=trip_id, event_type="trip_completed", detail="Passenger ended the trip"))
        await db.commit()
    last_point.pop(trip_id, None)
    deviation_counts.pop(trip_id, None)
    trip_distance_m.pop(trip_id, None)
    last_push_state.pop(trip_id, None)
    trip_telemetry_history.pop(trip_id, None)
    try:
        purged = await purge_expired_chunks(db)
        if purged["deleted_chunks"]:
            audit_logger.info(
                "event=evidence_trip_completion_purge trip_id=%s deleted_chunks=%s",
                trip_id,
                purged["deleted_chunks"],
            )
    except Exception:
        audit_logger.exception("Evidence completion purge failed for trip %s", trip_id)
    metrics.record_trip_completed(trip_id)
    payload = {"type": "trip_completed", "trip_id": trip_id, "status": "completed"}
    await broadcast(trip_id, payload)
    return payload

def _parse_optional_int(value, field_name: str) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise HTTPException(422, f"{field_name} must be an integer")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{field_name} must be an integer")


async def _parse_audio_chunk_request(
    request: Request,
) -> tuple[bytes | None, int | None, int, str]:
    content_type = (request.headers.get("content-type") or "").lower()
    chunk_type = "audio/m4a"
    sequence_raw = None
    duration_raw = None
    explicit_type = None
    audio_bytes: bytes | None = None

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        try:
            form = await request.form()
        except Exception as exc:
            raise HTTPException(422, f"Invalid form payload: {exc}")
        for field_name in ("file", "audio", "chunk", "audio_chunk"):
            val = form.get(field_name)
            if hasattr(val, "read"):
                audio_bytes = await val.read()
                uploaded_type = getattr(val, "content_type", None)
                if isinstance(uploaded_type, str) and uploaded_type.strip():
                    chunk_type = uploaded_type.split(";")[0].strip()
                break
            if isinstance(val, str) and val.strip() and field_name != "file":
                audio_bytes = _decode_base64_bytes(val)
                break
        if audio_bytes is None:
            for key in ("audio_base64", "base64", "audio_data", "data"):
                val = form.get(key)
                if isinstance(val, str) and val.strip():
                    audio_bytes = _decode_base64_bytes(val)
                    break
        sequence_raw = form.get("sequence_num")
        duration_raw = form.get("duration_ms")
        explicit_type = form.get("content_type")
    else:
        raw = await request.body()
        if "application/json" in content_type or (
            not content_type and raw.lstrip().startswith(b"{")
        ):
            try:
                payload = json.loads(raw) if raw.strip() else {}
            except Exception:
                raise HTTPException(422, "Invalid JSON payload")
            if not isinstance(payload, dict):
                raise HTTPException(422, "JSON payload must be an object")
            for key in ("audio_base64", "audio", "base64", "audio_data", "data"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    audio_bytes = _decode_base64_bytes(val)
                    break
            sequence_raw = payload.get("sequence_num")
            duration_raw = payload.get("duration_ms")
            explicit_type = payload.get("content_type")
        else:
            audio_bytes = raw
            if "audio/" in content_type or "application/octet-stream" in content_type:
                chunk_type = content_type.split(";")[0].strip() or chunk_type
            sequence_raw = request.query_params.get("sequence_num")
            duration_raw = request.query_params.get("duration_ms")
            explicit_type = request.query_params.get("content_type")

    sequence_num = _parse_optional_int(sequence_raw, "sequence_num")
    if sequence_num is not None and sequence_num < 1:
        raise HTTPException(422, "sequence_num must be >= 1")
    duration_ms = _parse_optional_int(duration_raw, "duration_ms")
    if duration_ms is None:
        duration_ms = DEFAULT_CHUNK_DURATION_MS
    if duration_ms < 1 or duration_ms > 120000:
        raise HTTPException(422, "duration_ms must be between 1 and 120000")
    if isinstance(explicit_type, str) and explicit_type.strip():
        chunk_type = explicit_type.split(";")[0].strip()
    if not chunk_type:
        chunk_type = "audio/m4a"
    return audio_bytes, sequence_num, duration_ms, chunk_type[:80]


@app.post("/api/trips/{trip_id}/audio-chunks")
async def upload_audio_chunk(
    trip_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    if trip.status != "active":
        raise HTTPException(409, "Audio evidence chunks can only be attached to an active trip")
    try:
        audio_bytes, sequence_num, duration_ms, chunk_type = await _parse_audio_chunk_request(request)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not audio_bytes:
        raise HTTPException(422, "Provide an audio chunk upload or audio_base64 payload.")
    if len(audio_bytes) > MAX_CHUNK_BYTES:
        raise HTTPException(413, "Audio chunk exceeds the 25 MB maximum size")
    try:
        chunk = await store_audio_chunk(
            db,
            trip_id=trip.id,
            audio_bytes=audio_bytes,
            sequence_num=sequence_num,
            duration_ms=duration_ms,
            content_type=chunk_type,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    serialized = serialize_chunk(chunk)
    db.add(
        AuditEvent(
            trip_id=trip_id,
            event_type="audio_chunk_stored",
            detail=json.dumps(
                {
                    "chunk_id": chunk.chunk_id,
                    "sequence_num": chunk.sequence_num,
                    "sha256_checksum": chunk.sha256_checksum,
                    "expires_at": serialized["expires_at"],
                }
            ),
        )
    )
    await db.commit()
    serialized["message"] = (
        f"Encrypted {max(1, round(duration_ms / 1000))}-second ambient audio chunk stored "
        f"with {EVIDENCE_TTL_DAYS}-day TTL."
    )
    return serialized


@app.post("/api/evidence/purge-expired")
async def purge_expired_evidence(
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    result = await purge_expired_chunks(db)
    audit_logger.info(
        "event=evidence_manual_purge deleted_chunks=%s deleted_files=%s",
        result["deleted_chunks"],
        result["deleted_files"],
    )
    return {
        "purged": True,
        **result,
        "message": (
            f"Expired encrypted audio chunks past their {EVIDENCE_TTL_DAYS}-day TTL "
            "were permanently deleted."
        ),
    }


@app.get("/api/trips/{trip_id}/events")
async def list_trip_events(trip_id: str, db: AsyncSession = Depends(get_db)):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    rows = (await db.execute(select(AuditEvent).where(AuditEvent.trip_id == trip_id).order_by(AuditEvent.id.desc()))).scalars().all()
    return [{"id": r.id, "trip_id": r.trip_id, "event_type": r.event_type, "detail": r.detail, "created_at": r.created_at.isoformat()} for r in rows]

async def process_telemetry_point(trip: Trip, point: GPSPoint, db: AsyncSession) -> dict:
    route = [Coordinate(**p) for p in json.loads(trip.route_json)]
    deviation = distance_to_route_m(point, route)
    now = point.recorded_at
    previous = last_point.get(point.trip_id)
    stopped_seconds = 0.0
    if previous:
        prev_lat, prev_lng, prev_time = previous
        moved_m = haversine_m(Coordinate(lat=prev_lat, lng=prev_lng), point)
        trip_distance_m[point.trip_id] = trip_distance_m.get(point.trip_id, 0.0) + moved_m
        if moved_m < 15.0:
            stopped_seconds = max(0.0, (now - prev_time).total_seconds())
    last_point[point.trip_id] = (point.lat, point.lng, now)
    if deviation > settings.deviation_alert_meters:
        deviation_counts[point.trip_id] = deviation_counts.get(point.trip_id, 0) + 1
    else:
        deviation_counts[point.trip_id] = 0

    history = trip_telemetry_history.get(point.trip_id)
    if history is None:
        history = deque(maxlen=TELEMETRY_HISTORY_MAXLEN)
        trip_telemetry_history[point.trip_id] = history
    history.append(
        {
            "lat": point.lat,
            "lng": point.lng,
            "speed_mps": point.speed_mps,
            "heading": point.heading,
            "recorded_at": now,
            "deviation_m": deviation,
        }
    )
    ml_result = analyze_kinematic_anomaly(
        history,
        deviation_m=deviation,
        consecutive_deviations=deviation_counts[point.trip_id],
        stopped_seconds=stopped_seconds,
        actual_distance_m=trip_distance_m.get(point.trip_id, 0.0),
        planned_distance_m=trip.route_distance_m or 0.0,
        now=now,
    )

    risk = assess_point(
        point,
        route,
        point.speed_mps,
        stopped_seconds,
        deviation,
        trip.solo_mode,
        consecutive_deviations=deviation_counts[point.trip_id],
        actual_distance_m=trip_distance_m.get(point.trip_id, 0.0),
        planned_distance_m=trip.route_distance_m,
        ml_anomaly=ml_result,
    )
    result = {
        "type": "telemetry_result",
        "trip_id": point.trip_id,
        "lat": point.lat,
        "lng": point.lng,
        **risk,
        "kinematic_features": ml_result.get("kinematic_features", {}),
        "recorded_at": now.isoformat(),
    }
    if risk["persistent_deviation"] or (trip.solo_mode and stopped_seconds >= settings.stopped_alert_seconds):
        result["type"] = "safety_alert"
        result["message"] = "A route or stop anomaly needs your attention. Check your surroundings and confirm whether you are safe."
        result = enrich_alert_payload(result, solo_mode=trip.solo_mode)
        metrics.record_alert_dispatched(risk["risk_level"])
        db.add(AuditEvent(trip_id=trip.id, event_type="route_or_stop_alert", detail=json.dumps(result)))
        await db.commit()
    elif risk["risk_score"] >= 35:
        result = enrich_alert_payload(result, solo_mode=trip.solo_mode)
    should_push = result.get("type") == "safety_alert" or result.get("risk_level") == "high"
    if should_push and is_high_priority_risk(result.get("risk_level"), result.get("risk_score")):
        try:
            await maybe_dispatch_trip_alert_push(db, trip, result)
        except Exception:
            audit_logger.exception("High-priority push dispatch failed for trip %s", point.trip_id)
    await broadcast(point.trip_id, result)
    return result

@app.post("/api/telemetry")
async def telemetry(point: GPSPoint, db: AsyncSession = Depends(get_db)):
    started = time.perf_counter()
    trip = await db.get(Trip, point.trip_id)
    if not trip or trip.status != "active":
        raise HTTPException(404, "Active trip not found")
    result = await process_telemetry_point(trip, point, db)
    metrics.record_gps_ingestion((time.perf_counter() - started) * 1000.0)
    return result

@app.post("/api/trips/{trip_id}/simulate")
async def simulate_trip(trip_id: str, body: SimulationRequest, db: AsyncSession = Depends(get_db)):
    trip = await db.get(Trip, trip_id)
    if not trip or trip.status != "active":
        raise HTTPException(404, "Active trip not found")
    last_point.pop(trip_id, None)
    deviation_counts.pop(trip_id, None)
    trip_distance_m.pop(trip_id, None)
    last_push_state.pop(trip_id, None)
    trip_telemetry_history.pop(trip_id, None)
    route = [Coordinate(**p) for p in json.loads(trip.route_json)]
    raw_points = generate_simulation_points(route, body.scenario)
    results = []
    for raw in raw_points:
        pt = GPSPoint(trip_id=trip_id, **raw)
        results.append(await process_telemetry_point(trip, pt, db))
    return {"trip_id": trip_id, "scenario": body.scenario, "steps": results, "final": results[-1] if results else None}

@app.post("/api/contacts")
async def add_contact(body: ContactCreate, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    existing = (await db.execute(select(TrustedContact).where(TrustedContact.phone_e164==body.phone_e164))).scalar_one_or_none()
    if existing: raise HTTPException(409, "This contact is already saved")
    contact = TrustedContact(owner_id=current_user.id if current_user else None, **body.model_dump())
    db.add(contact)
    await db.commit()
    await db.refresh(contact)
    return {
        "id": contact.id,
        "name": contact.name,
        "phone_e164": contact.phone_e164,
        "relationship": contact.relationship,
        "consent_status": contact.consent_status,
        "invite_token": contact.invite_token,
    }

@app.get("/api/contacts")
async def list_contacts(db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    stmt = select(TrustedContact).where(TrustedContact.owner_id == current_user.id) if current_user else select(TrustedContact).where(TrustedContact.owner_id.is_(None))
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": x.id,
            "name": x.name,
            "phone_e164": x.phone_e164,
            "relationship": x.relationship,
            "consent_status": x.consent_status,
            "invite_token": x.invite_token,
        }
        for x in rows
    ]

@app.post("/api/contacts/invite/{invite_token}/respond")
async def respond_contact_invite(invite_token: str, body: ContactInviteResponse, db: AsyncSession = Depends(get_db)):
    contact = (await db.execute(select(TrustedContact).where(TrustedContact.invite_token == invite_token))).scalar_one_or_none()
    if not contact:
        raise HTTPException(404, "Invitation token not found")
    contact.consent_status = "accepted" if body.action == "accept" else "revoked"
    contact.consented_at = datetime.now(timezone.utc) if body.action == "accept" else None
    await db.commit()
    return {
        "id": contact.id,
        "name": contact.name,
        "consent_status": contact.consent_status,
        "consented_at": contact.consented_at.isoformat() if contact.consented_at else None,
    }

@app.post("/api/trips/{trip_id}/share")
async def create_trip_share(trip_id: str, body: TripShareRequest, db: AsyncSession = Depends(get_db)):
    if not body.passenger_consent:
        raise HTTPException(400, "Explicit passenger consent is required to share a live trip")
    trip = await db.get(Trip, trip_id)
    if not trip or trip.status != "active":
        raise HTTPException(404, "Active trip not found")
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=body.expires_minutes)
    share = TripShare(trip_id=trip_id, consent_granted=True, active=True, expires_at=expires_at)
    db.add(share)
    db.add(AuditEvent(trip_id=trip_id, event_type="live_share_enabled", detail=f"Expiring share created until {expires_at.isoformat()}"))
    await db.commit()
    await db.refresh(share)
    return {
        "trip_id": trip_id,
        "share_token": share.share_token,
        "active": share.active,
        "expires_at": share.expires_at.isoformat(),
    }

@app.post("/api/trips/{trip_id}/share/revoke")
async def revoke_trip_share(trip_id: str, db: AsyncSession = Depends(get_db)):
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    shares = (await db.execute(select(TripShare).where(TripShare.trip_id == trip_id, TripShare.active == True))).scalars().all()
    for s in shares:
        s.active = False
    db.add(AuditEvent(trip_id=trip_id, event_type="live_share_revoked", detail=f"Revoked {len(shares)} active share link(s)"))
    await db.commit()
    return {"trip_id": trip_id, "revoked": len(shares), "active": False}

@app.get("/api/share/{share_token}")
async def get_shared_trip(share_token: str, db: AsyncSession = Depends(get_db)):
    share = (await db.execute(select(TripShare).where(TripShare.share_token == share_token))).scalar_one_or_none()
    if not share or not share.active or not share.consent_granted:
        raise HTTPException(404, "Shared trip link is inactive or not found")
    expires_at = share.expires_at if share.expires_at.tzinfo else share.expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(410, "Shared trip link has expired")
    trip = await db.get(Trip, share.trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    pos = last_point.get(trip.id)
    return {
        "trip_id": trip.id,
        "status": trip.status,
        "destination_label": trip.destination_label,
        "solo_mode": trip.solo_mode,
        "last_position": {"lat": pos[0], "lng": pos[1], "recorded_at": pos[2].isoformat()} if pos else None,
        "expires_at": expires_at.isoformat(),
    }

@app.delete("/api/contacts/{contact_id}")
async def delete_contact(contact_id: int, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    contact = await db.get(TrustedContact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    assert_owner(contact.owner_id, current_user)
    await db.delete(contact)
    await db.commit()
    return {"deleted": True, "id": contact_id}

async def _delete_user_data_scope(db: AsyncSession, owner_id: str | None) -> dict:
    """Permanently delete all persisted data owned by an authenticated or anonymous scope."""
    if owner_id is None:
        trip_scope = Trip.owner_id.is_(None)
        contact_scope = TrustedContact.owner_id.is_(None)
        device_scope = DeviceToken.user_id.is_(None)
        code_phrase_scope = CodePhraseConfig.owner_id.is_(None)
    else:
        trip_scope = Trip.owner_id == owner_id
        contact_scope = TrustedContact.owner_id == owner_id
        device_scope = DeviceToken.user_id == owner_id
        code_phrase_scope = CodePhraseConfig.owner_id == owner_id

    trip_ids = list((await db.execute(select(Trip.id).where(trip_scope))).scalars().all())
    deleted_shares = 0
    deleted_audit_events = 0
    deleted_audio_chunks = 0
    evidence_paths = []
    if trip_ids:
        share_result = await db.execute(delete(TripShare).where(TripShare.trip_id.in_(trip_ids)))
        audit_result = await db.execute(delete(AuditEvent).where(AuditEvent.trip_id.in_(trip_ids)))
        deleted_shares = max(0, share_result.rowcount or 0)
        deleted_audit_events = max(0, audit_result.rowcount or 0)
        deleted_audio_chunks, evidence_paths = await delete_chunks_for_trips(db, trip_ids)

    trips_result = await db.execute(delete(Trip).where(trip_scope))
    contacts_result = await db.execute(delete(TrustedContact).where(contact_scope))
    devices_result = await db.execute(delete(DeviceToken).where(device_scope))
    code_phrase_result = await db.execute(delete(CodePhraseConfig).where(code_phrase_scope))
    deleted_user_account = 0
    if owner_id is not None:
        user_result = await db.execute(delete(User).where(User.id == owner_id))
        deleted_user_account = max(0, user_result.rowcount or 0)
    await db.commit()
    if evidence_paths:
        unlink_evidence_paths(evidence_paths)

    # Clear live in-memory caches so deleted trips cannot resurface via share/WS paths.
    for tid in trip_ids:
        last_point.pop(tid, None)
        deviation_counts.pop(tid, None)
        trip_distance_m.pop(tid, None)
        last_push_state.pop(tid, None)
        trip_telemetry_history.pop(tid, None)
        connections.pop(tid, None)

    return {
        "trips": max(0, trips_result.rowcount or 0),
        "trusted_contacts": max(0, contacts_result.rowcount or 0),
        "trip_shares": deleted_shares,
        "audit_events": deleted_audit_events,
        "device_tokens": max(0, devices_result.rowcount or 0),
        "audio_chunks": deleted_audio_chunks,
        "code_phrase_configs": max(0, code_phrase_result.rowcount or 0),
        "user_account": deleted_user_account,
    }


@app.delete("/api/users/me/data")
async def delete_my_data(
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Permanently delete all stored Wayora AI data for the requesting user/device scope.

    Authenticated requests delete only that account's trips, trusted contacts,
    trip shares, audit events, push device tokens and account row. Unauthenticated
    requests delete only the anonymous (owner_id NULL) workspace records. Deleting
    another user's data is impossible because the scope is always derived from the
    verified bearer token, never from a request body.
    """
    if current_user is None and settings.require_auth:
        raise HTTPException(401, "Authentication required")
    scope = "authenticated_user" if current_user else "anonymous"
    owner_id = current_user.id if current_user else None
    counts = await _delete_user_data_scope(db, owner_id)
    audit_logger.info(
        "event=user_data_deleted scope=%s user_id=%s counts=%s",
        scope,
        owner_id,
        json.dumps(counts, sort_keys=True),
    )
    return {
        "deleted": True,
        "scope": scope,
        "user_id": owner_id,
        "deleted_counts": counts,
        "retention_note": "In-memory live trip caches for deleted trips were cleared. Backup copies, if any, expire under the documented retention window.",
        "message": (
            "All stored Wayora AI data for this scope was permanently deleted, including GPS trip "
            "records, trusted contacts, shared-trip links, audit events, encrypted audio evidence "
            "chunks, push device tokens and the account (when authenticated)."
        ),
    }


@app.post("/api/trips/{trip_id}/sos/deterrent")
async def sos_deterrent_mode(trip_id: str, body: DeterrentCallRequest, db: AsyncSession = Depends(get_db)):
    if body.trip_id != trip_id:
        raise HTTPException(400, "Trip ID mismatch")
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    db.add(AuditEvent(trip_id=trip_id, event_type="deterrent_call_mode", detail=body.note))
    await db.commit()
    return {
        "trip_id": trip_id,
        "mode": "deterrent_call",
        "script": "Hi, I'm sharing my live trip on Wayora AI right now—I'll be there in a few minutes.",
        "message": "Deterrent call mode recorded. This is a passenger safety aid, not a police dispatch.",
    }

@app.post("/api/trips/{trip_id}/sos")
async def sos(trip_id: str, body: SOSRequest, db: AsyncSession = Depends(get_db), current_user: User | None = Depends(get_optional_user)):
    if body.trip_id != trip_id:
        raise HTTPException(400, "Trip ID mismatch")
    if not body.user_confirmed:
        raise HTTPException(400, "SOS requires explicit user confirmation")
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    event = AuditEvent(trip_id=trip_id, event_type="user_sos", detail=f"[{body.tier}] {body.reason}")
    db.add(event)
    await db.commit()
    metrics.record_alert_dispatched("high")
    contact_stmt = select(TrustedContact).where(TrustedContact.owner_id == current_user.id) if current_user else select(TrustedContact).where(TrustedContact.owner_id.is_(None))
    contacts = (await db.execute(contact_stmt)).scalars().all()
    message = f"Wayora AI SOS: passenger requested help. Trip ID: {trip_id}. Contact the passenger directly. This alert is not a police dispatch."
    dispatch = await dispatch_sos_notifications(contacts, message)
    push_alert = {
        "type": "user_sos",
        "trip_id": trip_id,
        "risk_level": "high",
        "risk_score": 100,
        "message": f"Level-3 SOS: passenger requested help on trip {trip_id[:8]}. Open Wayora AI or contact them directly.",
        "tier": body.tier,
        "reason": body.reason,
    }
    push_tokens = await get_device_tokens_for_owner(db, current_user.id if current_user else None)
    try:
        push_result = await dispatch_high_priority_alert_push(push_tokens, push_alert, solo_mode=trip.solo_mode)
    except Exception:
        audit_logger.exception("High-priority SOS push dispatch failed for trip %s", trip_id)
        push_result = {
            "provider": "fcm",
            "mode": "error",
            "configured": False,
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": len(push_tokens),
            "detail": "High-priority push dispatch failed.",
        }
    push_summary = summarize_push_result(push_result)
    await broadcast(
        trip_id,
        {
            "type": "sos_recorded",
            "trip_id": trip_id,
            "tier": body.tier,
            "verified_deliveries": dispatch["verified_deliveries"],
            "push_mode": push_summary["mode"],
            "push_verified_deliveries": push_summary["verified_deliveries"],
        },
    )
    return {
        "accepted": True,
        "event": "user_sos",
        "tier": body.tier,
        "contact_notifications": dispatch["outcomes"],
        "verified_deliveries": dispatch["verified_deliveries"],
        "push": push_summary,
        "police_dispatch": "not configured; use your local official emergency channel",
        "message": "SOS event recorded. Do not assume help has arrived unless a contact or authority confirms.",
    }


@app.post("/api/trips/{trip_id}/silent-sos")
async def silent_sos(
    trip_id: str,
    body: SilentSOSRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Escalate a trip to Level-3 when the user's discreet code phrase is spoken.

    The response always stays calm and inconspicuous. Non-matching transcripts
    never create a SOS audit event, push notification, or contact dispatch.
    """
    trip = await db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    assert_owner(trip.owner_id, current_user)
    owner_id = current_user.id if current_user else None
    config = await _get_code_phrase_config(db, owner_id)
    record = (
        CodePhraseRecord(
            phrase_hash=config.phrase_hash,
            salt=config.phrase_salt,
            word_count=config.word_count,
        )
        if config is not None
        else None
    )
    if not transcript_matches_code_phrase(body.transcript, record):
        audit_logger.info(
            "event=silent_code_phrase_no_match trip_id=%s user_id=%s",
            trip.id,
            owner_id,
        )
        return {"triggered": False, "silent_ack": "No reminder needed.", "sos_level": 0}

    now = datetime.now(timezone.utc)
    audit_logger.warning(
        "event=silent_code_phrase_sos trip_id=%s user_id=%s sos_level=3 silent_mode=%s lat=%s lng=%s",
        trip.id,
        owner_id,
        body.silent_mode,
        body.lat,
        body.lng,
    )
    db.add(
        AuditEvent(
            trip_id=trip_id,
            event_type="silent_code_phrase_sos",
            detail=json.dumps(
                {
                    "sos_level": 3,
                    "severity": "critical",
                    "source": "voice_code_phrase",
                    "silent_mode": body.silent_mode,
                    "matched": True,
                    "lat": body.lat,
                    "lng": body.lng,
                }
            ),
        )
    )
    await db.commit()
    metrics.record_alert_dispatched("high")
    last_push_state[trip.id] = ("high", now)

    location_clause = ""
    if body.lat is not None and body.lng is not None:
        location_clause = (
            f" Last known location: {body.lat:.6f}, {body.lng:.6f}. "
            f"Maps: https://www.google.com/maps/search/?api=1&query={body.lat:.6f},{body.lng:.6f}."
        )
    contact_stmt = (
        select(TrustedContact).where(TrustedContact.owner_id == owner_id)
        if owner_id
        else select(TrustedContact).where(TrustedContact.owner_id.is_(None))
    )
    contacts = (await db.execute(contact_stmt)).scalars().all()
    contact_message = (
        f"Wayora AI silent SOS: the passenger used their discreet code phrase on trip {trip_id}."
        f"{location_clause} Contact the passenger directly. This alert is not a police dispatch."
    )
    dispatch = await dispatch_sos_notifications(contacts, contact_message)

    push_alert = {
        "type": "silent_code_phrase_sos",
        "trip_id": trip_id,
        "risk_level": "high",
        "risk_score": 100,
        "sos_level": 3,
        "lat": body.lat,
        "lng": body.lng,
        "message": (
            f"Level-3 Critical SOS: discreet code phrase matched on trip {trip_id[:8]}. "
            "Open Wayora AI or contact the passenger directly."
        ),
    }
    push_tokens = await get_device_tokens_for_owner(db, owner_id)
    try:
        await dispatch_high_priority_alert_push(push_tokens, push_alert, solo_mode=trip.solo_mode)
    except Exception:
        audit_logger.exception("High-priority silent SOS push dispatch failed for trip %s", trip_id)

    await broadcast(
        trip_id,
        {
            "type": "silent_sos_recorded",
            "trip_id": trip_id,
            "sos_level": 3,
            "silent_mode": body.silent_mode,
            "verified_deliveries": dispatch["verified_deliveries"],
        },
    )
    return {"triggered": True, "silent_ack": "Reminder noted.", "sos_level": 3}


@app.post("/api/trips/{trip_id}/fallback-events")
async def sync_fallback_event(
    trip_id: str,
    body: FallbackEventSync,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Persist an offline SIM SMS fallback event synced from the mobile app."""
    if body.trip_id != trip_id:
        raise HTTPException(400, "Trip ID mismatch")
    trip = await db.get(Trip, trip_id)
    if trip:
        assert_owner(trip.owner_id, current_user)
    detail = body.model_dump_json()
    event = AuditEvent(trip_id=trip_id, event_type="offline_sms_fallback", detail=detail)
    db.add(event)
    await db.commit()
    await db.refresh(event)
    audit_logger.info(
        "event=offline_sms_fallback_synced trip_id=%s event_id=%s risk_level=%s sms_status=%s",
        trip_id,
        body.event_id,
        body.risk_level,
        body.sms_status,
    )
    broadcast_payload = {
        "type": "offline_sms_fallback_logged",
        "trip_id": trip_id,
        "event_id": body.event_id,
        "risk_level": body.risk_level,
        "trigger": body.trigger,
        "sms_status": body.sms_status,
        "synced": True,
    }
    if trip:
        await broadcast(trip_id, broadcast_payload)
    return {
        "synced": True,
        "id": event.id,
        "trip_id": trip_id,
        "event_id": body.event_id,
        "event_type": "offline_sms_fallback",
        "message": "Offline SIM SMS fallback event synced.",
    }

@app.get("/api/emergency/numbers")
async def emergency_numbers(country: str = "IN"):
    return get_emergency_numbers(country)

@app.get("/api/platforms")
async def supported_platforms():
    return {"platforms": list_supported_platforms()}

@app.post("/api/platforms/{platform}/import")
async def import_platform_ride(
    platform: str,
    payload: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    try:
        adapter = get_ride_adapter(platform)
        normalized = adapter.parse_official_payload(payload)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, f"Invalid {platform} ride payload: {exc}")
    try:
        route = await get_route(normalized.origin, normalized.destination)
    except Exception as exc:
        raise HTTPException(502, f"Routing provider unavailable: {exc}")
    trip_id = str(uuid.uuid4())
    trip = Trip(
        id=trip_id,
        owner_id=current_user.id if current_user else None,
        origin_lat=normalized.origin.lat,
        origin_lng=normalized.origin.lng,
        destination_lat=normalized.destination.lat,
        destination_lng=normalized.destination.lng,
        destination_label=normalized.destination_label,
        route_json=json.dumps([p.model_dump() for p in route["geometry"]]),
        route_distance_m=route["distance_m"],
        route_duration_s=route["duration_s"],
    )
    db.add(trip)
    db.add(AuditEvent(trip_id=trip_id, event_type="platform_ride_imported", detail=f"Imported from {normalized.platform} ({normalized.external_ride_id})"))
    await db.commit()
    metrics.record_trip_started(trip_id)
    return {
        "trip_id": trip_id,
        "status": "active",
        "platform": normalized.platform,
        "verified_partner_api": normalized.verified_partner_api,
        "destination_label": normalized.destination_label,
        "route_distance_m": route["distance_m"],
        "route_duration_s": route["duration_s"],
        "route_geometry": [p.model_dump() for p in route["geometry"]],
    }
@app.get("/api/places/police")
async def police(lat: float, lng: float, radius_m: int = 5000, country: str = "IN"):
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise HTTPException(422, "Invalid coordinates")
    try:
        return {
            "results": await nearby_police(lat, lng, radius_m),
            "emergency_numbers": get_emergency_numbers(country),
            "dispatch_capability": "directory_lookup_only",
            "source": "OpenStreetMap",
            "warning": "Listings can be incomplete or stale. Verify the phone/location independently. This is not direct police dispatch.",
        }
    except Exception:
        raise HTTPException(502, "Police listing service unavailable")

@app.get("/api/safe-havens")
async def safe_havens(
    lat: float,
    lng: float,
    radius_m: int = 5000,
    country: str = "IN",
    limit: int = 10,
):
    """Nearby verified 24x7 safe havens with distance, direction and Google Maps links."""
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise HTTPException(422, "Invalid coordinates")
    if radius_m < 100 or radius_m > 20000:
        raise HTTPException(422, "radius_m must be between 100 and 20000")
    if limit < 1 or limit > 30:
        raise HTTPException(422, "limit must be between 1 and 30")
    try:
        results = await nearby_safe_havens(lat, lng, radius_m)
    except Exception:
        raise HTTPException(502, "Safe-haven listing service unavailable")
    emergency = get_emergency_numbers(country)
    helplines = emergency.get("helplines") or []
    requested = results[:limit]
    return {
        "results": requested,
        "count": len(requested),
        "center": {"lat": lat, "lng": lng},
        "radius_m": radius_m,
        "emergency_numbers": emergency,
        "helplines": helplines,
        "primary_helplines": [
            item for item in helplines if str(item.get("number")) in ("112", "181", "1091")
        ],
        "categories": [
            {"category": "hospital", "label": "24x7 Hospital"},
            {"category": "police", "label": "Police Station / Outpost"},
            {"category": "fuel", "label": "24x7 Fuel Station"},
        ],
        "dispatch_capability": "directory_lookup_only",
        "source": "OpenStreetMap",
        "warning": (
            "Directory lookup only. Listings can be incomplete or stale and do not constitute "
            "police/medical dispatch. Verify the phone/location independently and call 112 "
            "directly in an emergency."
        ),
    }

@app.post("/api/copilot/guidance")
async def copilot_guidance(body: CopilotRequest, db: AsyncSession = Depends(get_db)):
    solo_mode = body.solo_mode
    if body.trip_id:
        trip = await db.get(Trip, body.trip_id)
        if trip:
            solo_mode = trip.solo_mode
    return generate_copilot_guidance(
        risk_score=body.risk_score,
        risk_level=body.risk_level,
        deviation_m=body.deviation_m,
        reasons=body.reasons,
        question=body.question,
        solo_mode=solo_mode,
        city=body.city,
        hour=body.hour,
        anomaly_type=body.anomaly_type,
        ml_anomaly_score=body.ml_anomaly_score,
        contributing_factors=body.contributing_factors,
    )

@app.websocket("/ws/trips/{trip_id}")
async def trip_socket(websocket: WebSocket, trip_id: str):
    await websocket.accept()
    connections.setdefault(trip_id, set()).add(websocket)
    metrics.ws_connected()
    try:
        await websocket.send_json({"type": "ws_connected", "trip_id": trip_id, "message": "Live safety stream connected."})
        while True:
            raw = await websocket.receive_text()
            if not raw or not raw.lstrip().startswith("{"):
                continue
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong", "trip_id": trip_id})
                continue
            if "lat" not in data or "lng" not in data:
                continue
            # Allow GPS points to be streamed directly over the WebSocket.
            started = time.perf_counter()
            try:
                async with SessionLocal() as session:
                    trip = await session.get(Trip, trip_id)
                    if not trip or trip.status != "active":
                        await websocket.send_json(
                            {"type": "ws_error", "trip_id": trip_id, "detail": "Active trip not found"}
                        )
                        continue
                    point_fields = {
                        key: data[key]
                        for key in ("lat", "lng", "speed_mps", "accuracy_m", "heading", "recorded_at")
                        if key in data and data[key] is not None
                    }
                    try:
                        point = GPSPoint(trip_id=trip_id, **point_fields)
                    except Exception as exc:
                        await websocket.send_json(
                            {"type": "ws_error", "trip_id": trip_id, "detail": f"Invalid GPS point: {exc}"}
                        )
                        continue
                    await process_telemetry_point(trip, point, session)
                    metrics.record_gps_ingestion((time.perf_counter() - started) * 1000.0)
            except Exception:
                audit_logger.exception("WebSocket telemetry processing failed for trip %s", trip_id)
                try:
                    await websocket.send_json(
                        {"type": "ws_error", "trip_id": trip_id, "detail": "Telemetry processing failed"}
                    )
                except Exception:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        connections.get(trip_id, set()).discard(websocket)
        if not connections.get(trip_id):
            connections.pop(trip_id, None)
        metrics.ws_disconnected()
