<div align="center">

# Wayora AI: Real-Time Transit Safety & Anti-Scam Co-Pilot

**Deterministic Haversine route-corridor auditing** flags persistent off-route movement, unscheduled stops, and fare-padding detours, with a traffic-aware fare auditor that separates legitimate delays from commercial detours.<br/>
**Real-time WebSocket alerts** stream explainable risk scores and calm, grounded **multilingual AI co-pilot guidance** across 7 languages, backed by local transit RAG citations.<br/>
**Tiered SOS escalation** moves from silent check-in to deterrent call to confirmed SOS for consenting contacts, alongside map-based police and safe-haven directories plus one-tap emergency dialing.

[![CI](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![WebSockets](https://img.shields.io/badge/WebSockets-Real--Time-010101?logo=socketdotio&logoColor=white)](https://fastapi.tiangolo.com/advanced/websockets/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript 5.6](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Leaflet 1.9](https://img.shields.io/badge/Leaflet-1.9-199900?logo=leaflet&logoColor=white)](https://leafletjs.com/)
[![SQLite / PostGIS](https://img.shields.io/badge/SQLite%20%2F%20PostGIS-Dev%20%2F%20Prod-003B57?logo=sqlite&logoColor=white)](backend/migrations/001_postgis_schema.sql)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[Architecture](#system-architecture) • [Features](#key-features) • [Quickstart](#local-quickstart) • [Safety Disclaimer](#safety--privacy-disclaimer)

</div>

---

## System Architecture

```mermaid
flowchart LR
    PA["Passenger App / Simulator<br/>React + TypeScript + Leaflet<br/>GPS telemetry + 7-language UI"]
    API["FastAPI + WebSockets<br/>REST API · JWT auth<br/>/api/telemetry · /ws/trips/{trip_id}"]
    GEO["Deterministic Geo & Risk Engine<br/>Haversine corridor audit · stops · detour ratio<br/>Traffic-aware fare auditor + hybrid ML floor"]
    COP["AI Co-Pilot & Tiered SOS / Police Directory<br/>Grounded local RAG guidance (7 languages)<br/>Silent check-in → deterrent call → confirmed SOS<br/>OpenStreetMap police + safe-haven lookup"]
    DB[("SQLite (dev)<br/>PostgreSQL + PostGIS (prod)")]
    EXT["OSRM routing · OpenStreetMap/Overpass<br/>FCM push · Twilio SMS (optional)"]

    PA -->|"REST + WebSocket GPS"| API
    API -->|"route + telemetry"| GEO
    GEO -->|"deterministic score + reasons"| COP
    COP -->|"alert payload + grounded guidance"| API
    API -->|"WebSocket alerts"| PA
    API <--> DB
    API -.-> EXT
```

The passenger app or built-in simulator streams GPS points over REST (`POST /api/telemetry`) or directly over the live WebSocket (`/ws/trips/{trip_id}`). FastAPI evaluates deterministic Haversine corridor rules as the non-negotiable safety floor, fuses them with a pure-Python Isolation Forest + kinematic feature score, and enriches anomalies with locally grounded co-pilot guidance. Safety-critical decisions stay anchored to deterministic rules: ML can only raise the score, and the co-pilot layer never overrides risk scores or dispatches authorities.

## Key Features

- **Deterministic Haversine corridor auditing:** Versioned route geometry is measured with Haversine + local segment projection on every GPS update. Configurable thresholds cover deviation distance (`DEVIATION_ALERT_METERS=120`), persistence (`DEVIATION_PERSISTENCE_POINTS=3`), and unscheduled stops (`STOPPED_ALERT_SECONDS=120`). Signals are explainable reasons (`deviation_m`, `persistent_deviation`, `detour_ratio`), never hallucinated.
- **Traffic-aware fare-padding & scam detection:** Scores persistent off-route movement, long unscheduled stops, unusual speed, and actual-vs-planned distance inflation above `1.4` on a `0–100` low/medium/high scale. The fare auditor (`GET /api/trips/{trip_id}/fare-audit`) grounds tariff cards in local advisories, distinguishes `legitimate_traffic_delay` (duration increase, high congestion ratio, or documented diversion) from `commercial_fare_padding_detour` (distance inflation above `18%` without justification), itemises exact `₹` overcharges, and signs tamper-evident SHA-256 + HMAC receipts.
- **Real-time WebSocket alerts:** `/ws/trips/{trip_id}` broadcasts `ws_connected`, `telemetry_result`, `safety_alert`, `sos_recorded`, and `trip_completed` events with co-pilot guidance attached. `GET /api/metrics` exposes p50/p95 GPS ingestion latency, active WebSocket connections, trips, and alert counters.
- **Tiered SOS escalation:** Silent check-in countdown (10s), deterrent call mode, and explicitly confirmed SOS to consenting trusted contacts. Contact notification requires explicit consent and a verified SMS provider (e.g., Twilio); unconfigured environments log notifications as unsent. Police dispatch is never automatic.
- **Grounded multilingual AI co-pilot:** Answers “Why did I get an alert?”, “What should I do about SOS?”, “What is the auto fare at night in Bengaluru?”, and “Is this a meter scam?” using deterministic risk reasons plus citations from the local transit RAG knowledge base (`backend/data/transit_advisories.json`). Returns `decision_authority: deterministic_rules_only`, citations, grounded advisories, and 7-language UI guidance (English, Hindi, Kannada, Tamil, Telugu, Spanish, French).
- **Map-based police, 24x7 safe havens & emergency directory:** `GET /api/safe-havens` queries OpenStreetMap/Overpass for nearby 24x7 hospitals, police stations/outposts, and 24x7 fuel stations with distance, direction, verification status, and Google Maps navigation links, plus official helplines (`112`, `181`, `1091`). Directory lookup only — not an emergency dispatch channel.
- **Privacy, consent & auditability:** Optional JWT auth with ownership checks (`REQUIRE_AUTH=true`), expiring live-share links with revocation, consent-gated contact invitations, per-trip audit events, 7-day TTL for encrypted ambient audio evidence, and permanent deletion via `DELETE /api/users/me/data`.
- **Android companion (`mobile/`):** Expo React Native app with prominent background-location disclosure, adaptive foreground GPS (`20s` on-route / `5s` off-route), FCM high-priority alerts, offline SIM SMS fallback, vehicle plate OCR binding, encrypted ambient audio blackbox, and discreet voice code-phrase SOS.

**More documentation:** [Security & Privacy Checklist](SECURITY_AND_PRIVACY.md) • [Privacy Policy](docs/privacy.html) • [Play Store Release Guide](PLAY_STORE_RELEASE.md)

## Project Structure

```text
Wayora-AI/
├── .github/
│   └── workflows/
│       └── ci.yml                    # CI: backend pytest + frontend build (+ mobile checks)
├── backend/
│   ├── app/
│   │   ├── main.py                   # FastAPI routes, WebSocket stream, telemetry pipeline
│   │   ├── geo.py                    # Haversine, segment projection, route length, detour ratio
│   │   ├── risk.py                   # Deterministic safety floor + hybrid risk fusion
│   │   ├── ml_anomaly.py             # Pure-Python Isolation Forest + kinematic features
│   │   ├── fare_audit.py             # Traffic-aware tariff auditor + signed receipts
│   │   ├── rag.py                    # Local TF-IDF / semantic / metadata retriever
│   │   ├── copilot.py                # Grounded co-pilot guidance (never overrides risk)
│   │   ├── places.py                 # OSM/Overpass police + 24x7 safe havens + helplines
│   │   ├── alerts.py                 # Contact consent gate + verified SMS dispatch
│   │   ├── push.py                   # High-priority FCM HTTP v1 adapter + dry-run mode
│   │   ├── db.py                     # Async SQLAlchemy models (SQLite / PostgreSQL)
│   │   └── ...                       # auth, evidence, ocr, code_phrase, metrics, schemas
│   ├── data/transit_advisories.json  # Local transit, tariff, scam & helpline knowledge base
│   ├── migrations/001_postgis_schema.sql
│   ├── tests/                        # pytest suite (56 tests)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx                   # Dashboard, SOS tiers, co-pilot, contacts, sharing
│   │   ├── MapView.tsx               # Leaflet live position, route & police markers
│   │   ├── i18n.ts                   # 7-language UI strings
│   │   └── style.css
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.ts
│   └── .env.example
├── mobile/                           # Expo Android companion (GPS, SOS, privacy, voice guard)
├── docs/                             # GitHub Pages landing + privacy policy
├── LICENSE                           # Apache License 2.0 (Copyright 2026 ruksana-ux)
├── SECURITY_AND_PRIVACY.md           # Pre-pilot security & privacy checklist
├── PLAY_STORE_RELEASE.md             # EAS .aab & Play Console release guide
├── Dockerfile / render.yaml          # Backend container + Render blueprint
├── netlify.toml                      # Frontend React + Vite deployment config
└── README.md
```

## Local Quickstart

**Prerequisites:** Python 3.12, Node.js 20+, npm 10+. SQLite works out of the box for local development; no database server is required. OSRM routing and OpenStreetMap/Overpass lookups use internet access.

### Windows (PowerShell)

**Backend — Terminal 1 (from repository root):**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Frontend — Terminal 2 (from repository root):**

```powershell
cd frontend
npm ci
Copy-Item .env.example .env
npm run dev
```

**Tests & build (from repository root):**

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
cd ..\frontend
npm run build
```

### macOS / Linux

**Backend — Terminal 1 (from repository root):**

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Frontend — Terminal 2 (from repository root):**

```bash
cd frontend
npm ci
cp .env.example .env
npm run dev
```

**Tests & build (from repository root):**

```bash
cd backend
.venv/bin/python -m pytest -v
cd ../frontend
npm run build
```

- API docs: <http://localhost:8000/docs> • Health check: <http://localhost:8000/health>
- Frontend: <http://localhost:5173> (default `VITE_API_BASE=http://localhost:8000`)

### Key Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+aiosqlite:///./wayora.db` | SQLite for local dev; PostgreSQL/PostGIS URL for production |
| `FRONTEND_ORIGINS` | `http://localhost:5173` | Comma-separated CORS origins |
| `REQUIRE_AUTH` | `false` | Require JWT auth and ownership checks on protected routes |
| `JWT_SECRET` | dev-only value | Must be replaced with a strong secret before deployment |
| `VITE_API_BASE` | `http://localhost:8000` | Frontend REST + WebSocket base URL |
| `TWILIO_*` | empty | Optional verified SMS delivery for consenting contacts |
| `FIREBASE_CREDENTIALS_JSON` | empty | FCM service-account JSON; empty = verified dry-run/log mode |
| `WAYORA_EVIDENCE_KEY` | empty | Key for ambient audio encryption at rest; set in production |

`backend/.env`, `*.db`, virtual environments, `node_modules/`, `dist/`, and `backend/evidence_vault/` are git-ignored. Never commit secrets, local databases, or audio evidence artifacts.

## Safety & Privacy Disclaimer

- **Not an emergency service:** Wayora AI is a development and pilot foundation, not a certified emergency-response product.
- **Police directories are not dispatch:** Nearby police stations and 24x7 safe havens are sourced from OpenStreetMap/Overpass, and emergency numbers come from a static directory. These are lookup aids only — they do **not** constitute direct emergency dispatch, and Wayora AI never automatically contacts police. Listings may be incomplete or stale; verify contact details independently and call your local official emergency number directly when in danger.
- **Route deviations can be normal:** Traffic congestion, road closures, construction, and official diversions can move a vehicle outside the planned corridor. A deviation, detour ratio, or risk score is an explainable signal for a calm check-in — not proof of a scam or wrongdoing. The fare auditor separates high-duration/low-extra-distance traffic delays, high congestion ratios, and documented diversions from distance inflation above 18% without justification; its receipt is a passenger dispute aid, not a legal finding.
- **AI co-pilot limits:** The co-pilot translates deterministic metrics plus cited local advisories into calm guidance and never overrides safety rules, risk scores, or emergency decisions. ML anomaly scores are advisory signals that can only raise the deterministic floor. Local transit advisories and fare cards are reference knowledge that may be revised — verify the meter card, official notification, or in-app fare breakup before relying on exact amounts.
- **Consent & delivery honesty:** Trusted contacts must accept an invitation before receiving SOS notifications; SMS delivery is reported as verified only when a configured provider confirms it. Without `FIREBASE_CREDENTIALS_JSON`, push delivery stays in verified dry-run/log mode. In unconfigured environments, notifications are logged without claiming delivery.
- **Privacy & data control:** `docs/privacy.html` and the in-app Privacy & Data Safety modal describe GPS breadcrumb, trusted-contact, plate OCR, encrypted ambient audio, encryption, retention, and deletion practices. Ambient audio chunks record only during Level-2/Level-3 risk, expire after 7 days, and require microphone permission. `DELETE /api/users/me/data` permanently deletes stored data for the authenticated account (or anonymous scope) and cannot be undone.
- **Before real-user pilots:** Complete the checklist in [SECURITY_AND_PRIVACY.md](SECURITY_AND_PRIVACY.md), including HTTPS/WSS, secrets management, data retention, and legal review for each launch region.

## License

Licensed under the [Apache License 2.0](LICENSE). Copyright 2026 ruksana-ux.
