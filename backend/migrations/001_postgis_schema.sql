-- Wayora AI: PostgreSQL + PostGIS Production Migration Path
-- Run against PostgreSQL 15+ with PostGIS 3+ enabled.

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    email VARCHAR(160) UNIQUE NOT NULL,
    full_name VARCHAR(80) NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trips (
    id VARCHAR(36) PRIMARY KEY,
    owner_id VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    origin_geom GEOGRAPHY(Point, 4326) NOT NULL,
    destination_geom GEOGRAPHY(Point, 4326) NOT NULL,
    destination_label VARCHAR(160) NOT NULL,
    route_geom GEOGRAPHY(LineString, 4326),
    route_distance_m DOUBLE PRECISION NOT NULL DEFAULT 0,
    route_duration_s DOUBLE PRECISION NOT NULL DEFAULT 0,
    solo_mode BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_trips_route_geom ON trips USING GIST (route_geom);
CREATE INDEX IF NOT EXISTS idx_trips_owner_id ON trips (owner_id);

CREATE TABLE IF NOT EXISTS trusted_contacts (
    id SERIAL PRIMARY KEY,
    owner_id VARCHAR(36) REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    phone_e164 VARCHAR(20) UNIQUE NOT NULL,
    relationship VARCHAR(80) NOT NULL,
    consent_status VARCHAR(20) NOT NULL DEFAULT 'pending',
    invite_token VARCHAR(64) UNIQUE NOT NULL,
    consented_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS trip_shares (
    id SERIAL PRIMARY KEY,
    trip_id VARCHAR(36) NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    share_token VARCHAR(64) UNIQUE NOT NULL,
    consent_granted BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_events (
    id SERIAL PRIMARY KEY,
    trip_id VARCHAR(36) NOT NULL,
    event_type VARCHAR(60) NOT NULL,
    detail TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
