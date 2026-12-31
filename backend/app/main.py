import json, uuid, logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from .config import settings
from .db import init_db, get_db, User, Trip, TrustedContact, TripShare, AuditEvent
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
)
from .routing import get_route, generate_simulation_points
from .geo import distance_to_route_m, haversine_m
from .risk import assess_point
from .alerts import notify_contact, enrich_alert_payload, dispatch_sos_notifications
from .copilot import generate_copilot_guidance
from .places import nearby_police, get_emergency_numbers
from .ride_adapters import get_ride_adapter, list_supported_platforms

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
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

audit_logger = logging.getLogger("wayora.audit")

@app.get("/health")
async def health():
    return {"status":"ok", "service":"Wayora AI", "environment":settings.app_env, "auth_required": settings.require_auth}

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
        "message": "Trip loaded.",
    }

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
    payload = {"type": "trip_completed", "trip_id": trip_id, "status": "completed"}
    await broadcast(trip_id, payload)
    return payload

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
    )
    result = {
        "type": "telemetry_result",
        "trip_id": point.trip_id,
        "lat": point.lat,
        "lng": point.lng,
        **risk,
        "recorded_at": now.isoformat(),
    }
    if risk["persistent_deviation"] or (trip.solo_mode and stopped_seconds >= settings.stopped_alert_seconds):
        result["type"] = "safety_alert"
        result["message"] = "A route or stop anomaly needs your attention. Check your surroundings and confirm whether you are safe."
        result = enrich_alert_payload(result, solo_mode=trip.solo_mode)
        db.add(AuditEvent(trip_id=trip.id, event_type="route_or_stop_alert", detail=json.dumps(result)))
        await db.commit()
    elif risk["risk_score"] >= 35:
        result = enrich_alert_payload(result, solo_mode=trip.solo_mode)
    await broadcast(point.trip_id, result)
    return result

@app.post("/api/telemetry")
async def telemetry(point: GPSPoint, db: AsyncSession = Depends(get_db)):
    trip = await db.get(Trip, point.trip_id)
    if not trip or trip.status != "active":
        raise HTTPException(404, "Active trip not found")
    return await process_telemetry_point(trip, point, db)

@app.post("/api/trips/{trip_id}/simulate")
async def simulate_trip(trip_id: str, body: SimulationRequest, db: AsyncSession = Depends(get_db)):
    trip = await db.get(Trip, trip_id)
    if not trip or trip.status != "active":
        raise HTTPException(404, "Active trip not found")
    last_point.pop(trip_id, None)
    deviation_counts.pop(trip_id, None)
    trip_distance_m.pop(trip_id, None)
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
    contact_stmt = select(TrustedContact).where(TrustedContact.owner_id == current_user.id) if current_user else select(TrustedContact).where(TrustedContact.owner_id.is_(None))
    contacts = (await db.execute(contact_stmt)).scalars().all()
    message = f"Wayora AI SOS: passenger requested help. Trip ID: {trip_id}. Contact the passenger directly. This alert is not a police dispatch."
    dispatch = await dispatch_sos_notifications(contacts, message)
    await broadcast(trip_id, {"type": "sos_recorded", "trip_id": trip_id, "tier": body.tier, "verified_deliveries": dispatch["verified_deliveries"]})
    return {
        "accepted": True,
        "event": "user_sos",
        "tier": body.tier,
        "contact_notifications": dispatch["outcomes"],
        "verified_deliveries": dispatch["verified_deliveries"],
        "police_dispatch": "not configured; use your local official emergency channel",
        "message": "SOS event recorded. Do not assume help has arrived unless a contact or authority confirms.",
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
async def emergency_numbers(country: str = "IN"):
    return get_emergency_numbers(country)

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
    )

@app.websocket("/ws/trips/{trip_id}")
async def trip_socket(websocket: WebSocket, trip_id: str):
    await websocket.accept()
    connections.setdefault(trip_id, set()).add(websocket)
    await websocket.send_json({"type": "ws_connected", "trip_id": trip_id, "message": "Live safety stream connected."})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connections.get(trip_id, set()).discard(websocket)
