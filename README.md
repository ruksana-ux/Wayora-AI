# Wayora AI

**Wayora AI** is a consent-based, real-time travel safety and anti-scam companion built with **FastAPI**, **React + TypeScript + Leaflet**, and **deterministic geospatial risk scoring**.

## Important Safety Disclaimer
This project is a **development and pilot foundation**, **not a certified emergency-response product**.
- All safety-critical risk decisions (corridor deviation, persistence, unscheduled stops, detour ratio) are **deterministic and explainable**. The AI Co-Pilot translates deterministic scores into calm guidance and **never** overrides safety rules or triggers emergency dispatch.
- Police-station discovery (`OpenStreetMap/Overpass`) and emergency numbers are **directory lookups only**, not direct police dispatch.
- Contact notifications require explicit contact consent and a verified SMS provider (e.g., Twilio). In unconfigured environments, notifications are logged without claiming delivery.

## Architecture

```
+-----------------------------+        REST + WebSocket        +----------------------------------+
|  Frontend (React + TS)      | <----------------------------> |  Backend (FastAPI, Python)       |
|  - Leaflet MapView          |                                |  - Deterministic Geo & Risk Core |
|  - Route Simulator          |                                |  - WebSocket Alert Stream        |
|  - Wayora AI Co-Pilot       |                                |  - Grounded Co-Pilot Guidance    |
|  - Tiered SOS Controls      |                                |  - Consent & Live Trip Sharing   |
|  - 7-Language i18n          |                                |  - JWT Auth + Ownership Checks   |
+-----------------------------+                                +----------------------------------+
                                                                                |
                                                                                v
                                                               +----------------------------------+
                                                               |  SQLite (Dev) / PostGIS (Prod)   |
                                                               |  + Ride-Platform Adapters        |
                                                               +----------------------------------+
```

## Requirements
- Python 3.11+
- Node.js 20+

## Local Setup & Run Commands

### 1. Backend (Windows PowerShell)
```powershell
cd Wayora_AI\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 0.0.0.0 --port 8000
```
API docs: `http://localhost:8000/docs`

### 2. Frontend (Second Terminal)
```powershell
cd Wayora_AI\frontend
npm install
Copy-Item .env.example .env
npm run dev
```
Open `http://localhost:5173`.

## Test & Build Commands
```powershell
# Backend unit & integration tests
cd Wayora_AI\backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend TypeScript check & production build
cd Wayora_AI\frontend
npm run build
```

## Production Migration
- **Database:** See `backend/migrations/001_postgis_schema.sql` for the PostgreSQL + PostGIS schema with `GEOGRAPHY(Point/LineString, 4326)` and `GIST` spatial indexing.
- **Auth:** Set `REQUIRE_AUTH=true` and a strong `JWT_SECRET` in `backend/.env`.
- **Ride Platforms:** `backend/app/ride_adapters.py` provides modular adapters (`UberAdapter`, `OlaAdapter`, `NammaYatriAdapter`, `InternationalRideAdapter`) for official partner APIs without scraping.
