# Wayora AI: Real-Time Transit Safety & Anti-Scam Co-Pilot

**Wayora AI** is a consent-based transit safety companion that audits live GPS telemetry against a planned route using deterministic Haversine geometry, then streams explainable alerts to passengers and trusted contacts.

- **Deterministic route-corridor auditing:** Haversine distance-to-route checks flag off-corridor movement, persistent deviations, and unscheduled stops.
- **Fare-padding scam detection:** Consecutive deviation persistence, stop-duration checks, and planned-vs-actual detour ratios surface suspected long-route detours and fare padding.
- **Real-time alerts & grounded co-pilot guidance:** WebSocket safety alerts, tiered SOS escalation (silent check-in → deterrent call → confirmed contact alerts), nearby police directory lookup, and a 7-language interface with an AI co-pilot that translates deterministic risk into calm next steps.

[![CI](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![WebSockets](https://img.shields.io/badge/WebSockets-Real--Time-010101?logo=socketdotio&logoColor=white)](https://fastapi.tiangolo.com/advanced/websockets/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Leaflet](https://img.shields.io/badge/Leaflet-1.9-199900?logo=leaflet&logoColor=white)](https://leafletjs.com/)
[![SQLite / PostGIS](https://img.shields.io/badge/SQLite%20%2F%20PostGIS-Database-003B57?logo=sqlite&logoColor=white)](backend/migrations/001_postgis_schema.sql)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

**Quick Links:** [Architecture](#system-architecture) • [Features](#key-features) • [Quickstart](#local-quickstart) • [Safety Disclaimer](#safety--privacy-disclaimer)

## System Architecture

```mermaid
flowchart LR
    PA["Passenger App / Simulator<br/>React + TypeScript + Leaflet<br/>GPS telemetry + 7-language UI"]
    API["FastAPI + WebSockets<br/>REST API + JWT auth<br/>/api/telemetry + /ws/trips/{trip_id}"]
    ENG["Deterministic Geo & Risk Engine<br/>Haversine corridor distance<br/>Persistence · stops · detour ratio"]
    COP["AI Co-Pilot & Tiered SOS / Police Directory<br/>Grounded guidance (never overrides risk)<br/>Silent check-in → deterrent call → confirmed SOS<br/>OpenStreetMap police lookup + emergency numbers"]
    DB[("SQLite (dev)<br/>PostgreSQL + PostGIS (prod)")]
    EXT["OSRM routing<br/>OpenStreetMap / Overpass<br/>Twilio SMS (optional)"]

    PA -->|"telemetry + trip controls"| API
    API -->|"route + telemetry points"| ENG
    ENG -->|"risk score (0-100) + explainable reasons"| COP
    COP -->|"alert payload + guidance"| API
    API -->|"WebSocket push"| PA
    API <--> DB
    API -.->|"routing / directory / SMS"| EXT
```

**Telemetry flow:** the passenger app or built-in simulator sends GPS points over REST and keeps a live WebSocket open. FastAPI computes deterministic corridor and risk metrics, enriches anomalies with grounded co-pilot guidance, persists audit events, and broadcasts alerts. Safety-critical decisions stay in the deterministic engine; the co-pilot layer never overrides scores or dispatches authorities.

## Key Features

- **Deterministic Haversine corridor auditing:** Versioned route geometry is stored per trip, and each GPS point is measured against the route polyline (Haversine + local segment projection). Thresholds are configurable (`DEVIATION_ALERT_METERS=120`, `DEVIATION_PERSISTENCE_POINTS=3`, `STOPPED_ALERT_SECONDS=120`).
- **Fare-padding & scam-pattern detection:** Persistent off-route updates, long unscheduled stops, unusual speed, and an actual-vs-planned distance ratio above `1.4` are scored on a `0–100` low/medium/high scale with explicit reasons. The system flags anomalies, not criminal intent.
- **Real-time WebSocket alerts:** `/ws/trips/{trip_id}` broadcasts `ws_connected`, `telemetry_result`, `safety_alert`, `sos_recorded`, and `trip_completed` events with co-pilot guidance attached.
- **Tiered SOS escalation:** Silent check-in countdown (10s), deterrent call mode, and explicitly confirmed SOS to consenting trusted contacts. SMS delivery is verified only when Twilio is configured; otherwise notifications are safely logged and marked unsent. Police dispatch is never automatic.
- **Nearby police & emergency directory:** OpenStreetMap/Overpass lookup with distances and directions, plus emergency numbers for India, US, UK, Spain, and France. Directory lookup only — not an emergency dispatch channel.
- **Grounded AI co-pilot:** Answers questions such as “Why did I get an alert?”, “What should I do about SOS?”, and “How do I share my trip?” using the deterministic risk reasons. It returns `decision_authority: deterministic_rules_only`.
- **Consent, privacy & auditability:** Optional JWT auth with ownership checks (`REQUIRE_AUTH=true`), contact invitation consent required before SOS dispatch, explicit passenger consent for expiring live-share links, share revocation, and per-trip audit events.
- **Simulation lab:** Deterministic telemetry scenarios (`normal`, `traffic_diversion`, `off_route_scam`, `long_stop`) for reproducible demos and tests.
- **Ride-platform adapters:** Official payload import adapters for Uber, Ola, Namma Yatri, and international platforms — no scraping; partner API clients remain unconfigured until official credentials are supplied.
- **7-language interface:** English, Hindi, Kannada, Tamil, Telugu, Spanish, and French.

## Project Structure

```text
Wayora-AI/
├── .github/
│   └── workflows/
│       └── ci.yml                    # CI: backend pytest + frontend build + mobile type-check
├── backend/
│   ├── app/
│   │   ├── main.py                   # FastAPI routes, WebSocket stream, telemetry pipeline
│   │   ├── geo.py                    # Haversine, segment distance, route length, detour ratio
│   │   ├── risk.py                   # Explainable deterministic risk scoring
│   │   ├── routing.py                # OSRM route fetch + deterministic simulator scenarios
│   │   ├── copilot.py                # Grounded co-pilot guidance (never overrides risk)
│   │   ├── alerts.py                 # Contact consent gate + verified SMS dispatch
│   │   ├── places.py                 # OSM/Overpass police directory + emergency numbers
│   │   ├── auth.py                   # Password hashing, JWT, ownership checks
│   │   ├── ride_adapters.py          # Uber / Ola / Namma Yatri / international adapters
│   │   ├── db.py                     # Async SQLAlchemy models (SQLite dev / PostGIS prod)
│   │   ├── config.py                 # Pydantic settings (.env)
│   │   └── schemas.py                # Request/response models
│   ├── migrations/
│   │   └── 001_postgis_schema.sql    # PostgreSQL + PostGIS production schema
│   ├── tests/                        # pytest suite (geo, risk, API, auth, copilot, adapters)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx                   # Dashboard, SOS tiers, co-pilot, contacts, sharing
│   │   ├── MapView.tsx               # Leaflet map: live position, route, police markers
│   │   ├── i18n.ts                   # 7-language UI strings
│   │   └── style.css
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.ts
│   └── .env.example
├── mobile/
│   ├── App.tsx                       # Trip monitor UI, API URL, permissions, live status
│   ├── src/
│   │   ├── components/
│   │   │   └── LocationDisclosureModal.tsx  # Play-compliant prominent disclosure
│   │   └── services/
│   │       └── locationTracker.ts    # Foreground service, adaptive GPS, drift filter
│   ├── app.json                      # Android package, permissions, expo-location plugin
│   ├── package.json
│   ├── package-lock.json
│   └── .env.example
├── LICENSE                           # Apache License 2.0
├── SECURITY_AND_PRIVACY.md           # Pre-pilot security & privacy checklist
├── .gitignore
└── README.md
```

## Local Quickstart

**Prerequisites:** Python 3.12, Node.js 20+, npm 10+, and internet access for OSRM routing and OpenStreetMap/Overpass lookups. SQLite is used by default; no database server is required for local development.

### 1. Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
Copy-Item .env.example .env          # macOS/Linux: cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- API docs: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/health>

### 2. Frontend (React + Vite)

In a second terminal:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env          # macOS/Linux: cp .env.example .env
npm run dev
```

Open <http://localhost:5173>. The default `VITE_API_BASE` is `http://localhost:8000`.

### 3. Mobile App (`mobile/`)

The Expo React Native (TypeScript) Android app implements the Play Store prominent location disclosure, persistent foreground service notification, adaptive GPS polling, and live trip status.

```powershell
cd mobile
npm install
Copy-Item .env.example .env          # macOS/Linux: cp .env.example .env
npx expo start                       # or build a dev client: npx expo run:android
```

- `EXPO_PUBLIC_API_URL` defaults to `http://10.0.2.2:8000` for the Android emulator; set it to your computer's LAN IP for a physical device.
- The full-screen **Prominent Disclosure** is shown before any OS location dialog. Accepting requests foreground location first, then background location, and persists consent in AsyncStorage.
- Background location and the `Wayora AI Safety Monitor` foreground notification require an Android development build (`npx expo run:android`); Expo Go does not support background location.
- The GPS engine filters readings with accuracy worse than `25m` or stationary drift under `5m`, and polls every `20s` on-route or `5s` when off-route/elevated-risk.

### 4. Tests & Build

```powershell
# Backend tests (from repo root)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend type-check + production build
cd ..\frontend
npm run build

# Mobile TypeScript check
cd ..\mobile
npx tsc --noEmit
```

macOS/Linux equivalents:

```bash
cd backend && python -m pytest -v
cd frontend && npm run build
cd mobile && npx tsc --noEmit
```

The GitHub Actions workflow in `.github/workflows/ci.yml` runs the same checks on every push and pull request to `main` (Python 3.12 backend job, Node.js 20 frontend and mobile jobs).

### Key Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+aiosqlite:///./wayora.db` | SQLite for local dev; PostgreSQL/PostGIS URL for production |
| `FRONTEND_ORIGINS` | `http://localhost:5173` | Comma-separated CORS origins |
| `DEVIATION_ALERT_METERS` | `120` | Corridor distance threshold for an alert |
| `DEVIATION_PERSISTENCE_POINTS` | `3` | Consecutive off-route updates before persistent-deviation alert |
| `STOPPED_ALERT_SECONDS` | `120` | Solo-mode unscheduled stop threshold |
| `REQUIRE_AUTH` | `false` | Require JWT auth and ownership checks on protected routes |
| `JWT_SECRET` | dev-only value | Must be replaced with a strong secret before any deployment |
| `TWILIO_*` | empty | Optional verified SMS delivery for consenting contacts |
| `EXPO_PUBLIC_API_URL` | `http://10.0.2.2:8000` | Mobile app FastAPI base URL (Android emulator host default) |

`backend/.env` and `*.db` files are git-ignored; never commit secrets or local databases.

## Safety & Privacy Disclaimer

- **Not an emergency service:** Wayora AI is a development and pilot foundation, not a certified emergency-response product.
- **Police directories are not dispatch:** Nearby police stations are sourced from OpenStreetMap/Overpass and emergency numbers come from a static directory. These are lookup aids only — they do **not** constitute direct police dispatch, and Wayora AI never automatically contacts police. Listings may be incomplete or stale; verify contact details and location independently, and call your local official emergency number directly when in danger.
- **Route deviations can be normal:** Traffic congestion, road closures, construction, and official diversions can move a vehicle outside the planned corridor. A deviation, detour ratio, or risk score is an explainable signal for a calm check-in — not proof of a scam or wrongdoing.
- **AI co-pilot limits:** The co-pilot translates deterministic metrics into calm guidance and never overrides safety rules, risk scores, or emergency dispatch decisions.
- **Consent & delivery honesty:** Trusted contacts must accept an invitation before receiving SOS notifications; SMS delivery is reported as verified only when a configured provider confirms it. In unconfigured environments, messages are logged as not sent. Live-share links require explicit passenger consent, expire, and can be revoked.
- **Before real-user pilots:** Complete the checklist in [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md), including HTTPS/WSS, secrets management, data retention, and legal review for each launch region.

## License

Licensed under the [Apache License 2.0](LICENSE). Copyright 2026 ruksana-ux.
