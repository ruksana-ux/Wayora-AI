from datetime import datetime, timezone
from typing import Any, Optional, Literal
from pydantic import AliasChoices, BaseModel, Field

def utcnow():
    return datetime.now(timezone.utc)

class Coordinate(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

class TripCreate(BaseModel):
    origin: Coordinate
    destination: Coordinate
    destination_label: str = "Destination"
    platform: Optional[Literal["uber", "ola", "namma_yatri", "other", "manual"]] = "manual"
    solo_mode: bool = False
    locale: str = "en"

class GPSPoint(Coordinate):
    trip_id: str
    speed_mps: Optional[float] = Field(default=None, ge=0, le=100)
    accuracy_m: Optional[float] = Field(default=None, ge=0, le=1000)
    heading: Optional[float] = Field(default=None, ge=0, le=360)
    recorded_at: datetime = Field(default_factory=utcnow)

class ContactCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone_e164: str = Field(pattern=r"^\+[1-9]\d{7,14}$")
    relationship: str = "Trusted contact"

class ContactInviteResponse(BaseModel):
    action: Literal["accept", "revoke"]

class TripShareRequest(BaseModel):
    passenger_consent: bool = False
    expires_minutes: int = Field(default=120, ge=5, le=1440)

class SOSRequest(BaseModel):
    trip_id: str
    reason: str = "Passenger requested assistance"
    user_confirmed: bool = False
    tier: Literal["silent_checkin", "deterrent_call", "verified_dispatch"] = "verified_dispatch"

class DeterrentCallRequest(BaseModel):
    trip_id: str
    note: str = "Passenger activated deterrent call mode"

class CodePhraseUpdateRequest(BaseModel):
    code_phrase: str = Field(
        validation_alias=AliasChoices("code_phrase", "phrase", "discreet_code_phrase"),
        min_length=1,
        max_length=200,
    )

class SilentSOSRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=2000)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    silent_mode: bool = True

class SimulationRequest(BaseModel):
    scenario: Literal["normal", "traffic_diversion", "off_route_scam", "long_stop"]

class CopilotRequest(BaseModel):
    trip_id: Optional[str] = None
    question: str = Field(default="", max_length=500)
    risk_score: int = Field(default=0, ge=0, le=100)
    risk_level: Literal["low", "medium", "high"] = "low"
    deviation_m: float = Field(default=0.0, ge=0)
    reasons: list[str] = []
    solo_mode: bool = False
    city: Optional[str] = Field(default=None, max_length=80)
    hour: Optional[int] = Field(default=None, ge=0, le=23)
    anomaly_type: Optional[str] = Field(default=None, max_length=60)
    ml_anomaly_score: Optional[int] = Field(default=None, ge=0, le=100)
    contributing_factors: list[Any] = []

class UserRegister(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    full_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)

class UserLogin(BaseModel):
    email: str
    password: str

class TripResponse(BaseModel):
    trip_id: str
    status: str
    destination_label: str = "Destination"
    solo_mode: bool = False
    route_distance_m: Optional[float] = None
    route_duration_s: Optional[float] = None
    route_geometry: list[Coordinate] = []
    vehicle_plate: Optional[str] = None
    message: str


class VehiclePlateBindRequest(BaseModel):
    plate: str = Field(min_length=1, max_length=64)

class AuditEventOut(BaseModel):
    id: int
    trip_id: str
    event_type: str
    detail: str
    created_at: datetime

class DeviceRegisterRequest(BaseModel):
    user_id: Optional[str] = Field(default=None, max_length=36)
    device_token: str = Field(min_length=1, max_length=512)
    platform: Literal["android", "ios", "web"] = "android"

class DeviceRegisterResponse(BaseModel):
    registered: bool
    id: int
    user_id: Optional[str] = None
    platform: str
    device_token_preview: str
    updated_at: datetime
    message: str

class FallbackEventSync(BaseModel):
    event_id: str = Field(min_length=1, max_length=80)
    trip_id: str = Field(min_length=1, max_length=80)
    risk_level: Literal["medium", "high"]
    risk_score: Optional[int] = Field(default=None, ge=0, le=100)
    trigger: str = Field(min_length=1, max_length=40)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    maps_url: str = Field(min_length=1, max_length=300)
    vehicle_registration: Optional[str] = Field(default=None, max_length=32)
    message: str = Field(min_length=1, max_length=1000)
    contacts: list[str] = []
    sms_status: Optional[str] = Field(default=None, max_length=40)
    sms_result: Optional[str] = Field(default=None, max_length=300)
    created_at: datetime
