import secrets
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, Float, Boolean, DateTime, Text, Integer, inspect, text
from .config import settings

def _normalize_database_url(url: str) -> str:
    """Normalize Render/Heroku-style PostgreSQL URLs for SQLAlchemy asyncpg."""
    value = (url or "").strip()
    if value.startswith("postgres://"):
        value = "postgresql+asyncpg://" + value[len("postgres://"):]
    elif value.startswith("postgresql://"):
        value = "postgresql+asyncpg://" + value[len("postgresql://"):]
    elif value.startswith("postgresql+psycopg://"):
        value = "postgresql+asyncpg://" + value[len("postgresql+psycopg://"):]
    elif value.startswith("postgresql+psycopg2://"):
        value = "postgresql+asyncpg://" + value[len("postgresql+psycopg2://"):]
    # asyncpg expects `ssl=` rather than libpq's `sslmode=` query parameter.
    if value.startswith("postgresql+asyncpg://"):
        value = value.replace("sslmode=", "ssl=")
    return value


RESOLVED_DATABASE_URL = _normalize_database_url(settings.database_url)
is_sqlite = RESOLVED_DATABASE_URL.startswith("sqlite")
engine_kwargs = {"echo": False} if is_sqlite else {"echo": False, "pool_pre_ping": True}
engine = create_async_engine(RESOLVED_DATABASE_URL, **engine_kwargs)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Trip(Base):
    __tablename__ = "trips"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    origin_lat: Mapped[float] = mapped_column(Float)
    origin_lng: Mapped[float] = mapped_column(Float)
    destination_lat: Mapped[float] = mapped_column(Float)
    destination_lng: Mapped[float] = mapped_column(Float)
    destination_label: Mapped[str] = mapped_column(String(160))
    route_json: Mapped[str] = mapped_column(Text, default="[]")
    route_distance_m: Mapped[float] = mapped_column(Float, default=0)
    route_duration_s: Mapped[float] = mapped_column(Float, default=0)
    solo_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    vehicle_plate: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AudioEvidenceChunk(Base):
    __tablename__ = "audio_evidence_chunks"
    chunk_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    trip_id: Mapped[str] = mapped_column(String(36), index=True)
    sequence_num: Mapped[int] = mapped_column(Integer)
    sha256_checksum: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(80), default="audio/m4a")
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=15000)
    encryption: Mapped[str] = mapped_column(String(32), default="fernet")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class TrustedContact(Base):
    __tablename__ = "trusted_contacts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    phone_e164: Mapped[str] = mapped_column(String(20), unique=True)
    relationship: Mapped[str] = mapped_column(String(80))
    consent_status: Mapped[str] = mapped_column(String(20), default="pending")
    invite_token: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: secrets.token_urlsafe(24)
    )
    consented_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class TripShare(Base):
    __tablename__ = "trip_shares"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(String(36), index=True)
    share_token: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: secrets.token_urlsafe(24)
    )
    consent_granted: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(String(36))
    event_type: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DeviceToken(Base):
    __tablename__ = "device_tokens"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    device_token: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(20), default="android")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class CodePhraseConfig(Base):
    """Hashed discreet voice SOS code phrase scoped per user (NULL = anonymous)."""

    __tablename__ = "code_phrase_configs"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    phrase_hash: Mapped[str] = mapped_column(String(128))
    phrase_salt: Mapped[str] = mapped_column(String(64))
    word_count: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


def _ensure_schema_columns(sync_conn):
    inspector = inspect(sync_conn)
    if "trips" in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns("trips")}
        if "vehicle_plate" not in columns:
            sync_conn.execute(text("ALTER TABLE trips ADD COLUMN vehicle_plate VARCHAR(32)"))


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_schema_columns)


async def get_db():
    async with SessionLocal() as session:
        yield session
