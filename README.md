# Wayora AI: Real-Time Transit Safety & Anti-Scam Co-Pilot

**Wayora AI** is a consent-based transit safety companion that audits live GPS telemetry against a planned route using deterministic Haversine geometry, then streams explainable alerts to passengers and trusted contacts.

- **Hybrid ML + deterministic risk engine:** Haversine corridor rules remain a non-negotiable safety floor, while a self-contained pure-Python Isolation Forest + statistical kinematic scorer adds explainable anomaly signals (`deterministic_score`, `ml_anomaly_score`, `contributing_factors`) for speed variance, sudden heading reversals, stop spikes, night-time risk weighting, and detour progression.
- **Grounded transit scam & tariff RAG:** A local zero-external-API knowledge base of verified Indian transit advisories (Bengaluru/Karnataka auto and cab fare cards, 10 PM–5 AM night surcharge rules, airport/meter-tampering scam playbooks, and helplines such as `112` and `181`) is retrieved with hybrid TF-IDF + semantic + metadata scoring and cited by the AI co-pilot.
- **Real-time observability:** `GET /api/metrics` exposes live p50/p95 GPS ingestion latency, active WebSocket connections, total trips monitored, and alerts dispatched, plus a standalone concurrent WebSocket load benchmark (`backend/scripts/benchmark_ws.py`).
- **One-click cloud blueprints:** Multi-stage slim `Dockerfile` + `.dockerignore`, `render.yaml` (FastAPI + PostgreSQL), and `netlify.toml` (React + Vite frontend with API/WebSocket proxy headers).
- **Real-time alerts & grounded co-pilot guidance:** WebSocket safety alerts, tiered SOS escalation (silent check-in → deterrent call → confirmed contact alerts), nearby police directory lookup, and a 7-language interface with an AI co-pilot that translates deterministic risk into calm next steps.
- **High-priority FCM push notifications:** Level-2/3 safety alerts and SOS events dispatch through the FCM HTTP v1 adapter to registered mobile devices on the high-importance `wayora_sos_alerts` channel, with an explicit verified dry-run/log mode when Firebase credentials are not configured.
- **Offline SIM SMS fallback:** When the phone loses connectivity or telemetry uploads fail during an active Level-2/3 risk state, the mobile app queues a compact emergency SMS with trip ID, verified GPS, Google Maps pin, vehicle registration, and risk level for trusted contacts, then syncs the fallback event to FastAPI when back online.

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
    API["FastAPI + WebSockets<br/>REST API + JWT auth<br/>/api/telemetry + /ws/trips/{trip_id}<br/>GET /api/metrics"]
    DET["Deterministic Safety Floor<br/>Haversine corridor distance<br/>Persistence · stops · detour ratio"]
    ML["Hybrid ML Anomaly Detector<br/>Pure-Python Isolation Forest +<br/>kinematic feature statistics"]
    RAG["Local Transit RAG<br/>TF-IDF + semantic + metadata<br/>Advisories · fare rules · helplines"]
    COP["AI Co-Pilot & Tiered SOS / Police Directory<br/>Grounded citations (never overrides risk)<br/>Silent check-in → deterrent call → confirmed SOS<br/>OpenStreetMap police lookup + emergency numbers"]
    MET["In-Memory Metrics<br/>p50/p95 GPS latency<br/>WS connections · trips · alerts"]
    DB[("SQLite (dev)<br/>PostgreSQL + PostGIS (prod)")]
    EXT["OSRM routing<br/>OpenStreetMap / Overpass<br/>Twilio SMS (optional)"]

    PA -->|"REST / WebSocket GPS + trip controls"| API
    API -->|"route + telemetry points"| DET
    API -->|"30-point trip history"| ML
    DET -->|"deterministic_score (safety floor)"| ENG["Hybrid Risk Fusion<br/>max(det, round(0.7·det + 0.3·ml))"]
    ML -->|"ml_anomaly_score + factors"| ENG
    ENG -->|"hybrid breakdown + reasons"| COP
    RAG -->|"grounded advisories + citations"| COP
    COP -->|"alert payload + guidance"| API
    API -->|"WebSocket push"| PA
    API --> MET
    API <--> DB
    API -.->|"routing / directory / SMS"| EXT
```

**Telemetry flow:** the passenger app or built-in simulator streams GPS points over REST (`POST /api/telemetry`) or directly over the live WebSocket (`/ws/trips/{trip_id}`). FastAPI evaluates deterministic Haversine corridor rules as the non-negotiable safety floor, runs the pure-Python Isolation Forest + kinematic feature scorer over recent trip history, and fuses both into an explainable hybrid breakdown (`deterministic_score`, `ml_anomaly_score`, `contributing_factors`, `risk_score`). Anomalies are enriched with locally grounded co-pilot guidance retrieved from the transit RAG knowledge base, persisted as audit events, and broadcast with live telemetry counters on `GET /api/metrics`. Safety-critical decisions stay anchored to the deterministic engine; ML can only raise the score, and the co-pilot layer never overrides scores or dispatches authorities.

## Key Features

- **Deterministic Haversine corridor auditing:** Versioned route geometry is stored per trip, and each GPS point is measured against the route polyline (Haversine + local segment projection). Thresholds are configurable (`DEVIATION_ALERT_METERS=120`, `DEVIATION_PERSISTENCE_POINTS=3`, `STOPPED_ALERT_SECONDS=120`).
- **Fare-padding & scam-pattern detection:** Persistent off-route updates, long unscheduled stops, unusual speed, and an actual-vs-planned distance ratio above `1.4` are scored on a `0–100` low/medium/high scale with explicit reasons. The system flags anomalies, not criminal intent.
- **Real-time WebSocket alerts:** `/ws/trips/{trip_id}` broadcasts `ws_connected`, `telemetry_result`, `safety_alert`, `sos_recorded`, and `trip_completed` events with co-pilot guidance attached.
- **Tiered SOS escalation:** Silent check-in countdown (10s), deterrent call mode, and explicitly confirmed SOS to consenting trusted contacts. SMS delivery is verified only when Twilio is configured; otherwise notifications are safely logged and marked unsent. Police dispatch is never automatic.
- **Nearby police & emergency directory:** OpenStreetMap/Overpass lookup with distances and directions, plus emergency numbers for India, US, UK, Spain, and France. Directory lookup only — not an emergency dispatch channel.
- **Grounded AI co-pilot:** Answers questions such as “Why did I get an alert?”, “What should I do about SOS?”, “What is the auto fare at night in Bengaluru?”, and “Is this a meter scam?” using the deterministic risk reasons plus cited local advisories. It returns `decision_authority: deterministic_rules_only`, `citations`, and `grounded_advisories`; the RAG layer never changes risk scores.
- **Consent, privacy & auditability:** Optional JWT auth with ownership checks (`REQUIRE_AUTH=true`), contact invitation consent required before SOS dispatch, explicit passenger consent for expiring live-share links, share revocation, and per-trip audit events.
- **High-priority FCM push notifications (Phase 2):** `POST /api/devices/register` upserts a `device_tokens` record (`user_id`, `device_token`, `platform`, `updated_at`) and returns only a masked token preview. Level-2 (medium) and Level-3 (high) alerts, plus confirmed SOS events, dispatch alongside WebSocket alerts via `backend/app/push.py` using FCM HTTP v1 (`android.priority: "high"`, `channel_id: "wayora_sos_alerts"`, default sound, vibration pattern, `PUBLIC` lock-screen visibility, `PRIORITY_MAX`). Set `FIREBASE_CREDENTIALS_JSON` to a Firebase service-account JSON string for live delivery; when unset, the adapter runs in **verified dry-run/log mode**, logs masked payload previews, and always reports `verified_delivery: false` without claiming any push was sent. Provider/configuration failures are reported safely without crashing the alert pipeline.
- **Android push channel & payload handling:** the mobile app creates the high-importance `wayora_sos_alerts` channel, requests notification permission, obtains the native device push token (with graceful simulator/emulator fallback), registers it with the backend, and handles foreground, background, terminated, and notification-tap payloads. Background data-only payloads are rendered as local high-priority SOS notifications.
- **Offline SIM SMS fallback (Phase 2):** the mobile app monitors `expo-network` and persists a fallback queue in AsyncStorage. When `isConnected === false` or a telemetry upload fails during an active trip with Level-2/3 risk, it builds a compact emergency SMS containing the trip ID, verified `lat, lng`, Google Maps pin link, vehicle registration (if entered), and risk level, then opens `SMS.sendSMSAsync()` for configured trusted contacts. If SMS is unavailable (for example on an emulator), the payload is safely kept queued and logged. Each fallback event is later synced through `POST /api/trips/{trip_id}/fallback-events` (persisted as an `offline_sms_fallback` audit event). SMS success means the composer was handed to the device messaging app; delivery is never claimed as verified by the app.
- **Simulation lab:** Deterministic telemetry scenarios (`normal`, `traffic_diversion`, `off_route_scam`, `long_stop`) for reproducible demos and tests.
- **Ride-platform adapters:** Official payload import adapters for Uber, Ola, Namma Yatri, and international platforms — no scraping; partner API clients remain unconfigured until official credentials are supplied.
- **7-language interface:** English, Hindi, Kannada, Tamil, Telugu, Spanish, and French.

### Hybrid ML + Deterministic Risk Architecture

`backend/app/ml_anomaly.py` is a dependency-free, self-contained kinematic anomaly detector (no NumPy/scikit-learn needed, ideal for slim containers):

- **Features (normalized 0–1):** speed variance (std + coefficient of variation), sudden heading reversals (≥110° changes / U-turns), stop-duration spikes (longest stationary run vs. `STOPPED_ALERT_SECONDS`), time-of-day risk weighting (IST night window), and detour progression rate (persistence count, deviation magnitude/growth, and actual-vs-planned distance ratio).
- **Model:** a deterministic pure-Python Isolation Forest (fixed seed, synthetic baseline of ordinary urban trips) blended 50/50 with the calibrated statistical kinematic score. It returns `ml_anomaly_score` (0–100), `is_anomaly`, `kinematic_features`, `raw_metrics`, and per-feature `contributing_factors`.
- **Non-negotiable deterministic safety floor:** `backend/app/risk.py` keeps all existing Haversine corridor rules and fuses the ML score with `risk_score = min(100, max(deterministic_score, round(0.7 * deterministic_score + 0.3 * ml_anomaly_score)))`. ML can only raise a score, never lower it.
- **Trip telemetry response fields:** every telemetry result and alert now includes `deterministic_score`, `ml_anomaly_score`, `contributing_factors` (tagged `deterministic` or `ml` with explanation and contribution points), and `kinematic_features`. Existing fields (`risk_score`, `risk_level`, `reasons`, `deviation_m`, `persistent_deviation`, `copilot_guidance`) remain intact.

### Local Transit Scam & Tariff RAG

`backend/app/rag.py` + `backend/data/transit_advisories.json` provide fast, zero-external-API retrieval with no embedding service or API keys:

- **Knowledge base:** 11 structured local advisories covering Bengaluru/Karnataka auto and cab fare cards, the 10:00 PM–5:00 AM night surcharge window (1.5× auto meter fare), airport prepaid/toll scam playbooks, meter-tampering/fixed-fare playbooks, route-detour/long-stop guidance, app-based ride OTP safety, metro transit safety, and national helplines (`112`, `181`, `1091`, `100`, `108`, `1930`). Each record includes exact rules, passenger steps, source links, and a verification note.
- **Hybrid retriever:** lexical TF-IDF cosine similarity (with light suffix stemming) + semantic concept expansion + metadata boosts for city, time of day / night window, anomaly type, and question intent. Results return `tfidf_score`, `semantic_score`, and `metadata_boost` for explainability.
- **Co-pilot grounding:** `copilot.py` builds a query from the passenger question, deterministic reasons, anomaly type, city, and IST hour, retrieves the top local advisories, and returns `citations`, `grounded_advisories`, `rag` metadata, and grounded suggested steps. Existing safety wording and `decision_authority: deterministic_rules_only` are preserved; the co-pilot still never overrides deterministic risk. `POST /api/copilot/guidance` accepts optional `city`, `hour`, `anomaly_type`, `ml_anomaly_score`, and `contributing_factors`.
- **Fare accuracy caveat:** fare notifications are revised periodically. The knowledge base includes a `verification_note` and the co-pilot cites the reference rate card; passengers should verify the meter card/in-app breakup or latest official notification.

### Telemetry Metrics & WebSocket Benchmark

- **`GET /api/metrics`** returns a live in-memory snapshot from `backend/app/metrics.py`: `gps_ingestion_latency_ms` (`p50`, `p95`, `min`, `max`, `count`, plus flat `gps_ingestion_latency_p50_ms` / `gps_ingestion_latency_p95_ms`), `active_websocket_connections`, `total_trips_monitored`, `active_trips_tracked`, `completed_trips`, `alerts_dispatched`, `alerts_by_level`, `gps_points_ingested`, `uptime_seconds`, and `timestamp`.
- **GPS streaming over WebSockets:** `/ws/trips/{trip_id}` now accepts JSON GPS points (`lat`, `lng`, optional `speed_mps`, `accuracy_m`, `heading`, `recorded_at`) directly in addition to broadcasting safety events, so clients can stream telemetry over a single WebSocket.
- **Async load benchmark:** `backend/scripts/benchmark_ws.py` launches an in-process FastAPI server with deterministic routing and temporary SQLite (or targets `--url` for a running backend), opens concurrent trip WebSockets, streams an off-route scenario, and prints throughput (`events/sec`) plus p50/p95 alert latency and server metrics:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\benchmark_ws.py --trips 10 --points 6
```

### One-Click Render/Netlify Deployment

- **`Dockerfile` + `.dockerignore`:** multi-stage `python:3.12-slim` build with a virtualenv builder layer, non-root `wayora` runtime user, healthcheck against `/health`, and `${PORT}`-aware uvicorn command suitable for Render or any container host.
- **`render.yaml`:** Render Blueprint creating a managed PostgreSQL database (`wayora-postgres`) and the `wayora-ai-backend` Docker web service with `DATABASE_URL` wired from the database, generated `JWT_SECRET`, health check path `/health`, and optional FCM/Twilio secrets marked `sync: false`. `backend/app/db.py` normalizes `postgres://` / `postgresql://` (and `sslmode=`) URLs for SQLAlchemy `asyncpg`, and `asyncpg` is included in `backend/requirements.txt`.
- **`netlify.toml`:** Netlify build from `frontend/` (`npm run build`, publish `dist`, Node 20), `VITE_API_BASE` pointing at the Render backend, REST `/api/*` and WebSocket `/ws/*` redirects with `X-Forwarded-*` and `Upgrade: websocket` headers, SPA fallback, and security headers.
- **Deploy order:** (1) Render Dashboard → **New → Blueprint** → select this repo; the Blueprint provisions PostgreSQL + backend. (2) Update `FRONTEND_ORIGINS` in Render and `VITE_API_BASE` / redirect targets in `netlify.toml` if your service URL differs from `wayora-ai-backend.onrender.com`. (3) Netlify → **Add new site → Import an existing project** → select this repo; `netlify.toml` supplies all build settings. For WebSocket traffic, point the frontend directly at the Render HTTPS/WSS URL via `VITE_API_BASE` (Netlify’s CDN proxies REST redirects, while WSS should connect directly to the backend).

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
│   │   ├── risk.py                   # Hybrid risk fusion + deterministic safety floor
│   │   ├── ml_anomaly.py             # Pure-Python Isolation Forest + kinematic feature scoring
│   │   ├── rag.py                    # Zero-external-API hybrid TF-IDF/semantic/metadata retriever
│   │   ├── metrics.py                # In-memory rolling p50/p95 latency + WS/trip/alert metrics
│   │   ├── routing.py                # OSRM route fetch + deterministic simulator scenarios
│   │   ├── copilot.py                # RAG-grounded co-pilot guidance (never overrides risk)
│   │   ├── alerts.py                 # Contact consent gate + verified SMS dispatch + push hook
│   │   ├── push.py                   # High-priority FCM HTTP v1 adapter + dry-run mode
│   │   ├── places.py                 # OSM/Overpass police directory + emergency numbers
│   │   ├── auth.py                   # Password hashing, JWT, ownership checks
│   │   ├── ride_adapters.py          # Uber / Ola / Namma Yatri / international adapters
│   │   ├── db.py                     # Async SQLAlchemy models (SQLite dev / Postgres prod)
│   │   ├── config.py                 # Pydantic settings (.env)
│   │   └── schemas.py                # Request/response models
│   ├── data/
│   │   └── transit_advisories.json   # Verified local transit/tariff/scam/helpline knowledge base
│   ├── scripts/
│   │   └── benchmark_ws.py           # Async concurrent WebSocket GPS load benchmark
│   ├── migrations/
│   │   └── 001_postgis_schema.sql    # PostgreSQL + PostGIS production schema
│   ├── tests/                        # pytest suite (geo, risk, API, auth, copilot, push, ml_rag)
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
│   ├── App.tsx                       # Trip monitor, offline/emergency fallback status card + simulator
│   ├── src/
│   │   ├── components/
│   │   │   └── LocationDisclosureModal.tsx  # Play-compliant prominent disclosure
│   │   ├── config/
│   │   │   └── api.ts                # Shared API_BASE_URL
│   │   └── services/
│   │       ├── locationTracker.ts    # Foreground service, adaptive GPS, drift filter
│   │       ├── pushNotifications.ts  # SOS channel, FCM token/register, foreground/background handlers
│   │       └── offlineSmsFallback.ts # Network monitor, AsyncStorage queue, SIM SMS fallback + sync
│   ├── app.json                      # Android package, permissions, expo-location + expo-notifications plugins
│   ├── package.json
│   ├── package-lock.json
│   └── .env.example
├── Dockerfile                        # Multi-stage slim FastAPI backend image (non-root)
├── .dockerignore
├── render.yaml                       # One-click Render backend + PostgreSQL blueprint
├── netlify.toml                      # One-click Netlify React + Vite deployment (API/WS proxy headers)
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

**Phase 2 — push notifications and offline SIM SMS fallback**

- On startup the app creates the high-importance Android channel `wayora_sos_alerts` (sound, custom vibration pattern, `PUBLIC` lock-screen visibility), requests notification permission, obtains the native FCM device token, and registers it at `POST /api/devices/register`. The app UI shows the live push registration status. On emulators/simulators, or when a native token is unavailable, registration falls back gracefully without crashing.
- Foreground, background, terminated, and notification-tap payloads are handled. Data-only background payloads are presented as local high-priority SOS notifications, and the last received alert is shown in the app.
- **Offline & Emergency Fallback Status** card: shows live network status (`Online` or `Offline — SIM SMS Fallback Ready`), push registration status, and inputs for an optional vehicle registration plus comma-separated trusted contacts. Tap **Save Emergency Settings** to persist them.
- Tap **Simulate Offline Off-Route Test** to test the compressed emergency SMS payload locally without disabling PC or device internet. The test uses the active trip's verified GPS fix when available (otherwise a deterministic sample pin) and forces a Level-3 high-risk fallback event. Example payload: `Wayora SOS L3 HIGH | Trip: ... | GPS: lat, lng | Map: https://maps.google.com/?q=lat,lng | Vehicle: KA01AB1234`.
- When the device is offline or a telemetry upload fails during an active Level-2/3 risk state, the app queues the fallback event in AsyncStorage and opens the device SMS composer for trusted contacts via `SMS.sendSMSAsync()`. If SMS is unavailable, the payload stays safely queued and logged. Events sync to `POST /api/trips/{trip_id}/fallback-events` when online. SMS success means the composer was handed to the messaging app — delivery is **not** verified by Wayora AI.
- **Real FCM delivery requires a native Firebase setup:** add your Android Firebase `google-services.json` to the native build (for example via `android.googleServicesFile` in `app.json` or your EAS build configuration), and set backend `FIREBASE_CREDENTIALS_JSON` to the Firebase service-account JSON. Without these, the backend runs in verified dry-run/log mode and the mobile app reports its emulator/token fallback status.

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

# Optional: WebSocket load benchmark and live metrics (from backend/)
cd ..\backend
.\.venv\Scripts\python.exe scripts\benchmark_ws.py --trips 10 --points 6
# With the backend running locally: GET http://localhost:8000/api/metrics
```

macOS/Linux equivalents:

```bash
cd backend && python -m pytest -v
cd frontend && npm run build
cd mobile && npx tsc --noEmit
```

The GitHub Actions workflow in `.github/workflows/ci.yml` runs the same checks on every push and pull request to `main` (Python 3.12 backend job, Node.js 20 frontend and mobile jobs). Backend tests include `backend/tests/test_ml_rag.py`, which covers hybrid ML anomaly scoring, deterministic-floor fusion, local RAG advisory retrieval, grounded co-pilot citations, WebSocket GPS streaming, and the `/api/metrics` observability endpoint.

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
| `FIREBASE_CREDENTIALS_JSON` | empty | Firebase service-account JSON string for live FCM HTTP v1 delivery. Empty = verified dry-run/log mode; no live push is sent or claimed. Never commit this value. |
| `EXPO_PUBLIC_API_URL` | `http://10.0.2.2:8000` | Mobile app FastAPI base URL (Android emulator host default) |
| `VITE_API_BASE` | `http://localhost:8000` (Netlify: Render URL) | Frontend REST + WebSocket base URL; set to the Render URL in `netlify.toml` or Netlify env |
| `PORT` | `8000` | Container listen port (Render injects its own value; honored by the `Dockerfile`) |

`backend/.env` and `*.db` files are git-ignored; never commit secrets or local databases. RAG and metrics require **no** external API keys or extra services; the local advisory knowledge base ships in `backend/data/transit_advisories.json`.

## Safety & Privacy Disclaimer

- **Not an emergency service:** Wayora AI is a development and pilot foundation, not a certified emergency-response product.
- **Police directories are not dispatch:** Nearby police stations are sourced from OpenStreetMap/Overpass and emergency numbers come from a static directory. These are lookup aids only — they do **not** constitute direct police dispatch, and Wayora AI never automatically contacts police. Listings may be incomplete or stale; verify contact details and location independently, and call your local official emergency number directly when in danger.
- **Route deviations can be normal:** Traffic congestion, road closures, construction, and official diversions can move a vehicle outside the planned corridor. A deviation, detour ratio, or risk score is an explainable signal for a calm check-in — not proof of a scam or wrongdoing.
- **AI co-pilot limits:** The co-pilot translates deterministic metrics plus cited local advisories into calm guidance and never overrides safety rules, risk scores, or emergency dispatch decisions. ML anomaly scores are advisory signals that can only raise the deterministic floor; they are not proof of wrongdoing. Local transit advisories and fare cards are reference knowledge that may be revised — verify the meter card, official notification, or in-app fare breakup before relying on exact amounts.
- **Consent & delivery honesty:** Trusted contacts must accept an invitation before receiving SOS notifications; SMS delivery is reported as verified only when a configured provider confirms it. In unconfigured environments, messages are logged as not sent. Live-share links require explicit passenger consent, expire, and can be revoked.
- **Push & offline SMS honesty:** Without `FIREBASE_CREDENTIALS_JSON` the backend runs FCM in verified dry-run/log mode and never claims a push was delivered. On mobile, `SMS.sendSMSAsync()` opens the device messaging app; a handed-off composer is not proof that an SMS was actually sent or delivered. Offline fallback events are synced for audit when connectivity returns.
- **Before real-user pilots:** Complete the checklist in [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md), including HTTPS/WSS, secrets management, data retention, and legal review for each launch region.

## License

Licensed under the [Apache License 2.0](LICENSE). Copyright 2026 ruksana-ux.
