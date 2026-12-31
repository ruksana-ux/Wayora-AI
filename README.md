# Wayora AI: Real-Time Transit Safety & Anti-Scam Co-Pilot

**Wayora AI** is a consent-based transit safety companion that audits live GPS telemetry against a planned route using deterministic Haversine geometry, then streams explainable alerts to passengers and trusted contacts.

- **Hybrid ML + deterministic risk engine:** Haversine corridor rules remain a non-negotiable safety floor, while a self-contained pure-Python Isolation Forest + statistical kinematic scorer adds explainable anomaly signals (`deterministic_score`, `ml_anomaly_score`, `contributing_factors`) for speed variance, sudden heading reversals, stop spikes, night-time risk weighting, and detour progression.
- **Grounded transit scam & tariff RAG:** A local zero-external-API knowledge base of verified Indian transit advisories (Bengaluru/Karnataka auto and cab fare cards, 10 PM–5 AM night surcharge rules, airport/meter-tampering scam playbooks, and helplines such as `112` and `181`) is retrieved with hybrid TF-IDF + semantic + metadata scoring and cited by the AI co-pilot.
- **Real-time observability:** `GET /api/metrics` exposes live p50/p95 GPS ingestion latency, active WebSocket connections, total trips monitored, and alerts dispatched, plus a standalone concurrent WebSocket load benchmark (`backend/scripts/benchmark_ws.py`).
- **One-click cloud blueprints:** Multi-stage slim `Dockerfile` + `.dockerignore`, `render.yaml` (FastAPI + PostgreSQL), and `netlify.toml` (React + Vite frontend with API/WebSocket proxy headers).
- **Real-time alerts & grounded co-pilot guidance:** WebSocket safety alerts, tiered SOS escalation (silent check-in → deterrent call → confirmed contact alerts), nearby police directory lookup, and a 7-language interface with an AI co-pilot that translates deterministic risk into calm next steps.
- **High-priority FCM push notifications:** Level-2/3 safety alerts and SOS events dispatch through the FCM HTTP v1 adapter to registered mobile devices on the high-importance `wayora_sos_alerts` channel, with an explicit verified dry-run/log mode when Firebase credentials are not configured.
- **Offline SIM SMS fallback:** When the phone loses connectivity or telemetry uploads fail during an active Level-2/3 risk state, the mobile app queues a compact emergency SMS with trip ID, verified GPS, Google Maps pin, vehicle registration, and risk level for trusted contacts, then syncs the fallback event to FastAPI when back online.
- **Traffic-aware fare auditor (Phase 3):** `GET /api/trips/{trip_id}/fare-audit` returns a tamper-evident **Trip Fare & Route Audit Receipt** grounded in Karnataka/Bengaluru auto and cab fare cards, separating legitimate traffic/roadblock delays from commercial fare-padding detours (distance inflation above 18% without traffic justification) and computing the exact expected vs. actual fare and ₹ overcharge.
- **24x7 Safe Havens & one-tap 112 (Phase 3):** `GET /api/safe-havens` ranks verified 24x7 hospitals, police stations/outposts, and 24x7 fuel stations by priority and distance with compass direction and Google Maps driving navigation links, alongside official helplines `112`, `181`, and `1091`. The active trip screen has a prominent **Call 112 Emergency** button plus a live **Safe Haven & Fare Audit** card with **Navigate to Safe Haven** and **Export Dispute Receipt**.
- **Google Play privacy & data-safety compliance (Phase 3/4):** Responsive static [`docs/privacy.html`](docs/privacy.html) and matching in-app **Privacy & Data Safety** modal cover GPS breadcrumbs, trusted contacts, vehicle plate OCR, encrypted ambient audio chunks with a 7-day TTL, HTTPS/WSS and at-rest encryption, retention limits, and permanent deletion via `DELETE /api/users/me/data`. Background location stays strictly blocked until explicit disclosure acceptance, and GPS jitter filtering enforces the 25 m accuracy / 0.5 m/s stationary / 20 s on-route vs. 5 s off-route rules.
- **Vehicle plate OCR scanner (Phase 4):** `POST /api/ocr/plate` accepts a camera/upload photo, base64 image, or raw text and normalizes Indian standard (`KA-06-AB-1234`) and Bharat-series (`24-BH-1234-AA`) plates using `pytesseract` + Pillow when available, with a deterministic regex/heuristic fallback. The mobile `PlateScannerModal` snaps a plate before boarding or during an active trip (with manual/sample entry for emulators), binds the verified `vehicle_plate` to the active trip, and shows a `Vehicle Bound: <plate>` badge.
- **Encrypted ambient audio blackbox (Phase 4):** During Level-2/Level-3 risk alerts on an active trip, `mobile/src/services/audioBlackbox.ts` records 15-second ambient chunks and uploads them to `POST /api/trips/{trip_id}/audio-chunks`. `backend/app/evidence.py` encrypts each chunk at rest (Fernet or authenticated HMAC-SHA256 stream fallback) in gitignored `backend/evidence_vault/`, stores metadata + SHA-256 checksum with a 7-day TTL, and purges expired chunks at startup, on trip completion, via `POST /api/evidence/purge-expired`, and on explicit data deletion. The badge shows `Audio Blackbox: Standby` or `Audio Blackbox: Recording 15s Chunk`.
- **Voice-activated discreet SOS / Code-Phrase Trigger (Phase 5):** Passengers configure a personal discreet code phrase (default `"remind me to water the plants"`) through `POST /api/users/me/code-phrase`, stored only as a salted SHA-256 hash (`backend/app/code_phrase.py`, `code_phrase_configs` table). The mobile **Discreet Voice Guard** matches continuous on-device speech transcripts (case- and punctuation-insensitive substring matching) and, on a match during an active trip, silently calls `POST /api/trips/{trip_id}/silent-sos`. The backend normalizes the transcript, escalates the trip to **Level-3 Critical SOS**, writes a `silent_code_phrase_sos` security audit log and `AuditEvent`, triggers high-priority FCM push + trusted-contact dispatch adapters, and returns the calm response `{"triggered": true, "silent_ack": "Reminder noted.", "sos_level": 3}`. The phone shows no siren, red flash, or aggressive vibration; it starts the encrypted 15-second audio blackbox, queues offline SIM SMS fallback when cellular data is unreachable, and shows only `Reminder saved` after the silent test.
- **Play Store packaging & release readiness (Phase 6):** `mobile/eas.json` configures `development` (internal dev-client APK), `preview` (internal standalone APK), and `production` (signed Android App Bundle `.aab` with `autoIncrement: true` for Google Play `versionCode` releases). `mobile/app.json` declares version `1.0.0`, `android.versionCode: 1`, package `com.ruksanaux.wayoraai`, adaptive icon + splash assets, and Play Store permissions. Root/mobile `.easignore` files exclude `backend/`, `frontend/`, `.venv/`, `*.db`, `backend/evidence_vault/`, and `node_modules/` from EAS cloud uploads; `.gitignore` excludes `.env`, `*.db`, keystores (`*.jks`, `*.keystore`), signed binaries, and evidence vaults. `docs/privacy.html` covers every Google Play Data Safety disclosure and `docs/index.html` provides a clean GitHub Pages landing/redirect; CI runs backend pytest, frontend build, mobile TypeScript, and `npx expo config --type public`; see [`PLAY_STORE_RELEASE.md`](PLAY_STORE_RELEASE.md).

[![CI](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ruksana-ux/Wayora-AI/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![WebSockets](https://img.shields.io/badge/WebSockets-Real--Time-010101?logo=socketdotio&logoColor=white)](https://fastapi.tiangolo.com/advanced/websockets/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Leaflet](https://img.shields.io/badge/Leaflet-1.9-199900?logo=leaflet&logoColor=white)](https://leafletjs.com/)
[![SQLite / PostGIS](https://img.shields.io/badge/SQLite%20%2F%20PostGIS-Database-003B57?logo=sqlite&logoColor=white)](backend/migrations/001_postgis_schema.sql)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

**Quick Links:** [Architecture](#system-architecture) • [Features](#key-features) • [Quickstart](#local-quickstart) • [Privacy Policy](docs/privacy.html) • [Play Store Release](PLAY_STORE_RELEASE.md) • [Safety Disclaimer](#safety--privacy-disclaimer)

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
    FARE["Traffic-Aware Fare Auditor + Safe Havens<br/>Tariff-grounded receipts (SHA-256 + HMAC)<br/>24x7 OSM lookup · helplines 112 / 181 / 1091"]
    DB[("SQLite (dev)<br/>PostgreSQL + PostGIS (prod)")]
    EXT["OSRM routing<br/>OpenStreetMap / Overpass<br/>Twilio SMS (optional)"]

    PA -->|"REST / WebSocket GPS + trip controls"| API
    API -->|"route + telemetry points"| DET
    API -->|"30-point trip history"| ML
    API <-->|"fare-audit receipts + safe havens"| FARE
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
- **Nearby police, 24x7 safe havens & emergency directory:** OpenStreetMap/Overpass lookup with distances and directions plus emergency numbers for India, US, UK, Spain, and France. `GET /api/safe-havens` prioritises 24x7 hospitals, police stations/outposts, and 24x7 fuel stations with Google Maps navigation links, and India includes `112`, `181`, and `1091`. Directory lookup only — not an emergency dispatch channel; call `112` directly in an emergency.
- **Grounded AI co-pilot:** Answers questions such as “Why did I get an alert?”, “What should I do about SOS?”, “What is the auto fare at night in Bengaluru?”, and “Is this a meter scam?” using the deterministic risk reasons plus cited local advisories. It returns `decision_authority: deterministic_rules_only`, `citations`, and `grounded_advisories`; the RAG layer never changes risk scores.
- **Consent, privacy & auditability:** Optional JWT auth with ownership checks (`REQUIRE_AUTH=true`), contact invitation consent required before SOS dispatch, explicit passenger consent for expiring live-share links, share revocation, and per-trip audit events.
- **High-priority FCM push notifications (Phase 2):** `POST /api/devices/register` upserts a `device_tokens` record (`user_id`, `device_token`, `platform`, `updated_at`) and returns only a masked token preview. Level-2 (medium) and Level-3 (high) alerts, plus confirmed SOS events, dispatch alongside WebSocket alerts via `backend/app/push.py` using FCM HTTP v1 (`android.priority: "high"`, `channel_id: "wayora_sos_alerts"`, default sound, vibration pattern, `PUBLIC` lock-screen visibility, `PRIORITY_MAX`). Set `FIREBASE_CREDENTIALS_JSON` to a Firebase service-account JSON string for live delivery; when unset, the adapter runs in **verified dry-run/log mode**, logs masked payload previews, and always reports `verified_delivery: false` without claiming any push was sent. Provider/configuration failures are reported safely without crashing the alert pipeline.
- **Android push channel & payload handling:** the mobile app creates the high-importance `wayora_sos_alerts` channel, requests notification permission, obtains the native device push token (with graceful simulator/emulator fallback), registers it with the backend, and handles foreground, background, terminated, and notification-tap payloads. Background data-only payloads are rendered as local high-priority SOS notifications.
- **Offline SIM SMS fallback (Phase 2):** the mobile app monitors `expo-network` and persists a fallback queue in AsyncStorage. When `isConnected === false` or a telemetry upload fails during an active trip with Level-2/3 risk, it builds a compact emergency SMS containing the trip ID, verified `lat, lng`, Google Maps pin link, vehicle registration (if entered), and risk level, then opens `SMS.sendSMSAsync()` for configured trusted contacts. If SMS is unavailable (for example on an emulator), the payload is safely kept queued and logged. Each fallback event is later synced through `POST /api/trips/{trip_id}/fallback-events` (persisted as an `offline_sms_fallback` audit event). SMS success means the composer was handed to the device messaging app; delivery is never claimed as verified by the app.
- **Traffic-aware fare auditor & tamper-evident receipts (Phase 3):** `GET /api/trips/{trip_id}/fare-audit` builds a **Trip Fare & Route Audit Receipt** grounded in the local advisory tariff cards: auto ₹36 first 2 km + ₹18/km (1.5× between 10:00 PM and 5:00 AM IST), cab ₹100 first 4 km + ₹24/km (cars ≤ ₹10 lakh), and `cab_premium` ₹115 first 4 km + ₹28/km (₹10–15 lakh). It classifies routes as `fair_route`, `legitimate_traffic_delay` (high duration increase with minimal extra distance, high congestion ratio, or documented diversion), or `commercial_fare_padding_detour` (distance inflation strictly above `18%` without justification), computes exact `expected_fare_inr` / `actual_fare_inr` / `overcharge_inr` / `tariff_excess_inr` in ₹, and signs the receipt with SHA-256 + HMAC-SHA256. Tolls/fees are itemised pass-throughs and are never night-multiplied; waiting rates are labelled reference assumptions because the advisory cards do not fix them.
- **24x7 Safe Havens & one-tap 112 (Phase 3):** `GET /api/safe-havens?lat=&lng=&radius_m=5000&limit=10&country=IN` queries OpenStreetMap/Overpass for 24x7 hospitals, police stations/outposts, and 24x7 fuel stations, ranks verified listings first (hospital → police → fuel, then nearest), and returns `distance_m`, `distance_km`, compass `direction`, `bearing_deg`, verification status, `google_maps_navigation_url` (`travelmode=driving`), and official helplines `112`, `181`, and `1091`. Directory lookup only — never automatic dispatch. The mobile active-trip screen adds a prominent red **Call 112 Emergency** button (`tel:112`) plus a **Safe Haven & Fare Audit** card with nearest haven, **Navigate to Safe Haven**, live `Fair Route` vs. `Potential Overcharge: +₹X` status, and **Export Dispute Receipt**.
- **Play Store privacy, data safety & permanent deletion (Phase 3/4):** Responsive [`docs/privacy.html`](docs/privacy.html) and the matching mobile [`PrivacyDataSafetyModal.tsx`](mobile/src/components/PrivacyDataSafetyModal.tsx) explain GPS breadcrumbs, trusted contacts, ephemeral plate OCR, encrypted ambient audio chunks (7-day TTL), HTTPS/WSS and at-rest encryption, retention limits, and deletion. `DELETE /api/users/me/data` permanently deletes the authenticated account's trips, GPS records, trusted contacts, share links, audit events, encrypted audio chunk rows/vault files, push tokens, and account (or only anonymous records for anonymous requests) and clears live in-memory trip caches; the in-app button calls it with a destructive confirmation. `LocationDisclosureModal.tsx` strictly blocks `ACCESS_BACKGROUND_LOCATION` until explicit **Accept & Continue**; `locationTracker.ts` rejects accuracy worse than `25 m`, stationary speed below `0.5 m/s`, and movement under `5 m`, while polling every `20 s` on-route and `5 s` off-route/elevated-risk.
- **Vehicle plate OCR scanner (Phase 4):** `backend/app/ocr.py` normalizes Indian standard and Bharat-series plates with position-aware OCR confusion repair, and `POST /api/ocr/plate` accepts multipart image upload, base64 image, or raw text payloads. Verified plates bind atomically to an active trip (`vehicle_plate` column + `vehicle_plate_bound` audit event) when `trip_id` is supplied; `POST /api/trips/{trip_id}/vehicle-plate` provides explicit manual binding. Invalid plates return HTTP 200 with `valid: false`; missing payloads return 422; non-active trips return 409. The mobile `PlateScannerModal` uses `expo-camera` with manual/sample entry (`KA-06-AB-1234`, `KA 01 MH 9999`, `24-BH-1234-AA`) for emulators and shows `Vehicle Bound: <plate>`.
- **Encrypted ambient audio blackbox (Phase 4):** `mobile/src/services/audioBlackbox.ts` records 15-second ambient chunks with `expo-av` only while an active trip reports Level-2 (`medium`) or Level-3 (`high`) risk, uploads each chunk to `POST /api/trips/{trip_id}/audio-chunks` with a SHA-256 checksum on the backend, and stops cleanly when risk resolves or the trip ends. `backend/app/evidence.py` encrypts chunks at rest with `cryptography.Fernet` (or a dependency-free authenticated HMAC-SHA256 stream cipher fallback) into gitignored `backend/evidence_vault/`, auto-generating an ephemeral development key when `WAYORA_EVIDENCE_KEY` is unset. Metadata rows store `chunk_id`, `trip_id`, `sequence_num`, `sha256_checksum`, `created_at`, and `expires_at` (+7 days). Expired chunks are purged at startup, on trip completion, via `POST /api/evidence/purge-expired`, and on `DELETE /api/users/me/data`. The mobile badge shows `Audio Blackbox: Standby` or `Audio Blackbox: Recording 15s Chunk`.
- **Voice-activated discreet SOS / Code-Phrase Trigger (Phase 5):** `POST /api/users/me/code-phrase` stores/updates a per-user (or anonymous-workspace) custom discreet phrase as a salted SHA-256 hash plus word count, never raw text; when unconfigured the documented default `"remind me to water the plants"` is used. `POST /api/trips/{trip_id}/silent-sos` accepts `{"transcript", "lat", "lng", "silent_mode"}` and performs normalized, punctuation/case-insensitive contiguous word-window matching (including chatter before/after the phrase). Non-matches return HTTP 200 with `triggered: false` and write no SOS audit event. Matches escalate to Level-3 Critical SOS: `silent_code_phrase_sos` structured audit log + persisted `AuditEvent` (no raw transcript stored), high-priority FCM push, consent-gated trusted-contact dispatch with location/Maps link, WebSocket broadcast, and the calm inconspicuous response `{"triggered": true, "silent_ack": "Reminder noted.", "sos_level": 3}`. `DELETE /api/users/me/data` removes the hashed code-phrase config (`code_phrase_configs` in `deleted_counts`). The mobile `voiceCodePhrase.ts` service wraps optional `expo-speech-recognition` native recognition (`ExpoSpeechRecognition`) with a graceful Expo Go/no-module fallback, normalizes continuous transcripts, and on match calls silent-sos, starts the encrypted audio blackbox, and queues `offlineSmsFallback.ts` when cellular data is unreachable. `CodePhraseCard.tsx` provides phrase customization, hands-free listening ON/OFF, and a **Simulate Spoken Phrase** test showing only `Reminder saved`.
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

### Traffic-Aware Fare Auditor, Safe Havens & Play Store Privacy (Phase 3)

#### Fare audit & tamper-evident receipt

- **`GET /api/trips/{trip_id}/fare-audit`** (optional query params: `vehicle_type` = `auto` | `cab` | `cab_premium`, `actual_fare`, `actual_distance_m`, `actual_duration_s`, `traffic_congestion_ratio`, `documented_diversion`, `waiting_minutes`, `tolls_and_fees_inr`, `hour` = 0–23 IST) returns a **Trip Fare & Route Audit Receipt** (`receipt_type`, `receipt_id`, `tariff`, `route_audit`, `fare_breakdown`, `verdict`, `integrity`). When actual distance/duration are omitted it falls back to live trip tracking/telemetry history and finally the planned route, and labels the `distance_source` / `duration_source` used.
- **Grounded tariff cards (`backend/app/fare_audit.py`):** auto = ₹36 for the first 2 km + ₹18/km, 1.5× night multiplier 10:00 PM–5:00 AM IST; `cab` = ₹100 first 4 km + ₹24/km (cars ≤ ₹10 lakh); `cab_premium` = ₹115 first 4 km + ₹28/km (₹10–15 lakh). Waiting charges are clearly labelled reference assumptions (auto ₹1/min, cab ₹2/min after 5 free minutes) because the advisory JSON does not fix a rate. Tolls/parking/airport fees are itemised pass-throughs and never night-multiplied. The cab card notes a reported night surcharge but does not fix a multiplier, so no cab night multiplier is invented. Every receipt cites its `advisory_id` (`ka-bengaluru-auto-fare-card` / `ka-bengaluru-cab-fare-card`) and local RAG citations.
- **Traffic vs. commercial detour classification:** `classify_route_detour` returns `fair_route`, `legitimate_traffic_delay`, or `commercial_fare_padding_detour`. Distance inflation **strictly above 18%** without justification is commercial fare padding; high duration increase (≥ 25%) with minimal extra distance, an effective congestion ratio ≥ 1.25, or a `documented_diversion` makes the extra time/distance legitimate traffic delay.
- **Exact ₹ math:** `fare_breakdown` contains itemised `expected` and `actual_route_tariff` calculations with formulas, plus `expected_fare_inr`, `actual_fare_inr`, `actual_route_tariff_inr`, `fare_difference_inr`, `overcharge_inr = max(0, actual_fare_inr − expected_fare_inr)`, `overcharge_display` (`+₹X`), and `tariff_excess_inr`. `verdict.label` is `Fair Route` or `Potential Overcharge: +₹X`.
- **Tamper-evident integrity:** `integrity` carries a SHA-256 digest of the canonical sorted-key JSON of every top-level field except `integrity`, plus an HMAC-SHA256 signature using the server secret (`JWT_SECRET`); `verify_receipt_integrity(receipt)` checks both.

#### 24x7 Safe Havens & emergency helplines

- **`GET /api/safe-havens?lat=&lng=&radius_m=5000&limit=10&country=IN`** returns `results`, `count`, `emergency_numbers`, `helplines`, `primary_helplines` (`112`, `181`, `1091`), `categories`, and an explicit `dispatch_capability: "directory_lookup_only"` warning. `radius_m` accepts 100–20000; `limit` accepts 1–30.
- **Categorisation & ranking (`backend/app/places.py`):** verified 24x7 hospitals (priority 1), police stations/outposts (priority 2), and 24x7 fuel stations (priority 3) sort before unverified listings (+10) and then by distance. `opening_hours=24/7` or a hospital emergency department marks 24x7; police stations with no restrictive hours are assumed staffed but still flagged to verify locally. Each result includes `distance_m`, `distance_km`, `bearing_deg`, compass `direction`, `verification_status`, `google_maps_navigation_url` (`https://www.google.com/maps/dir/?api=1&destination=...&travelmode=driving`), and `navigation_url`.
- **Official Indian helplines:** `112` (ERSS unified emergency), `181` (National Women's Helpline), and `1091` (Bengaluru/Karnataka Women Helpline), alongside `100`, `108`, and `1930` in the emergency directory. Directory lookup only — never automatic dispatch.

#### Privacy, data safety & permanent deletion

- **Static policy:** [`docs/privacy.html`](docs/privacy.html) (served at `https://ruksana-ux.github.io/Wayora-AI/privacy.html` when GitHub Pages publishes `/docs`) is a responsive, accessible, self-contained policy covering GPS breadcrumbs, trusted contacts, vehicle plate OCR (ephemeral image processing), encrypted ambient audio chunks, HTTPS/WSS and at-rest encryption, 7-day audio TTL, retention limits, sharing, and deletion.
- **Matching in-app modal:** `mobile/src/components/PrivacyDataSafetyModal.tsx` is reachable from the **Privacy & Data Safety** card on the home screen and mirrors the policy, with an **Open Online Privacy Policy** button and a destructive-confirm **Delete My Stored Data** action that calls `DELETE /api/users/me/data`.
- **`DELETE /api/users/me/data`:** an authenticated request deletes only the token owner's trips, trip shares, audit events, trusted contacts, encrypted ambient audio chunk rows/vault files, push device tokens, and user account row; an anonymous request deletes only anonymous (`owner_id IS NULL`) records. In-memory trip caches (telemetry buffer, deviation counters, distance accumulators, push state, connections) are cleared, and the response reports `deleted`, `scope`, `user_id`, and `deleted_counts` (including `audio_chunks`).
- **Retention limits:** live GPS telemetry uses a rolling in-memory buffer of the last **30 points** per active trip that is cleared at trip end; stored trips, route geometry, audit events, trusted contacts, share links, and push tokens are retained for at most **90 days** in pilot deployments, then deleted, or immediately on request. Encrypted ambient audio chunks expire automatically **7 days** after creation and are purged at startup, on trip completion, via `POST /api/evidence/purge-expired`, and on data deletion. On-device AsyncStorage settings remain until cleared or the app is uninstalled.
- **Background consent gating:** `LocationDisclosureModal.tsx` exposes `isBackgroundLocationAllowed()` / `hasAcceptedLocationDisclosure()`; only an explicitly stored `accepted` consent allows `requestBackgroundPermissionsAsync()`. `locationTracker.ts` checks the same gate in `startTripTracking()` and the background task before uploading any point.
- **GPS jitter filtering & adaptive polling:** `validateLocationSample()` rejects accuracy worse than `25 m`, reported stationary speed below `0.5 m/s`, and movement under `5 m`; polling adapts between `20 s` on-route and `5 s` off-route/elevated-risk.
- **Play Store compliance map:** [`PLAY_STORE_RELEASE.md`](PLAY_STORE_RELEASE.md) documents permissions justifications, Data Safety form mappings, disclosure flow, release checklist, and honest limitations.

### Vehicle Plate OCR Scanner & Encrypted Audio Blackbox (Phase 4)

#### Plate OCR & trip binding

- **Normalization (`backend/app/ocr.py`):** `normalize_plate`, `extract_plate_candidates`, `analyze_plate_text`, and `recognize_plate` handle Indian standard plates (`SS-DD-LL-NNNN`, with state-code validation, 2-digit district padding, series letters, and 1-4 digit numbers) and Bharat-series plates (`YY-BH-NNNN-XX`, year 20-39). They repair common OCR confusions position-aware (`O -> 0` in digits, `0 -> O` in letters) and scan noisy/glued OCR text with token-window and substring candidates. Standard states include all Indian states/UTs plus legacy codes (`OR`, `UA`, `TS`, `TG`).
- **OCR pipeline:** when `pytesseract`, Pillow, and a host Tesseract binary are available, images are EXIF-transposed, grayscale-upscaled, and read with `--psm 11` (falling back to `--psm 7`); otherwise a deterministic readable-ASCII byte fallback and regex normalizer run, with `engine`, `used_ocr`, and `fallback_used` reported honestly. The camera image is processed only for OCR and is not stored.
- **`POST /api/ocr/plate`:** accepts `multipart/form-data` (`file`/`image`/`plate_image`/`photo`, `image_base64`, or `text`/`raw_text`/`plate_text` plus optional `trip_id`), JSON (`text`, `image_base64`/`base64`/`image_data`, optional `trip_id`), `text/plain`, or raw image bytes. It returns `valid`, `normalized_plate`, `plate`, `format` (`standard`/`bharat_series`), `state_code`, `state_name`, `raw_text`, `candidates`, `engine`, `used_ocr`, `fallback_used`, `message`, and `trip_binding`. Invalid plate text returns HTTP 200 with `valid: false`; missing payload returns 422; unknown trip returns 404; binding to a non-active trip returns 409.
- **Trip binding:** the `Trip.vehicle_plate` nullable column is added with a runtime `ALTER TABLE` migration in `init_db()`. Supplying `trip_id` with a valid plate binds atomically and appends a `vehicle_plate_bound` audit event; `POST /api/trips/{trip_id}/vehicle-plate` (`{"plate": "..."}`) performs explicit manual binding. `GET /api/trips/{trip_id}` includes `vehicle_plate`.

#### Encrypted ambient audio evidence

- **`POST /api/trips/{trip_id}/audio-chunks`:** accepts multipart `file`/`audio`/`chunk` upload, JSON `audio_base64`/`audio`, or raw audio bytes plus optional `sequence_num` (auto-incremented per trip when omitted) and `duration_ms` (default `15000`, max `120000`; chunk max 25 MB). Only active trips accept chunks (409 otherwise). Each response includes `chunk_id` (`evc-<uuid>`), `trip_id`, `sequence_num`, `sha256_checksum` of the plaintext audio, `created_at`, `expires_at`, `ttl_days: 7`, `stored: true`, and `encrypted: true`.
- **At-rest encryption (`backend/app/evidence.py`):** chunks are written to `backend/evidence_vault/<chunk_id>.enc` (gitignored) encrypted with `cryptography.Fernet` (`WYEF1:` prefix) when available, otherwise an authenticated HMAC-SHA256 counter-mode stream cipher (`WYEF2:` prefix). The key is derived from `WAYORA_EVIDENCE_KEY`; when unset, an ephemeral per-process development key is generated automatically. Tampered ciphertext fails authentication.
- **TTL purge:** `POST /api/evidence/purge-expired` deletes expired metadata rows and vault files; FastAPI lifespan startup purge and `complete_trip` also purge expired chunks automatically, and `DELETE /api/users/me/data` deletes all audio chunk rows and files for the deleted trips (reporting `audio_chunks` in `deleted_counts`).
- **Mobile audio service (`mobile/src/services/audioBlackbox.ts`):** observes tracking risk state through `syncAudioBlackboxForRisk(tripId, riskLevel)`; when risk is `medium` (Level-2) or `high` (Level-3) on an active trip it requests microphone permission, records 15-second `expo-av` chunks via `Audio.Recording`, uploads them as multipart `audio/m4a`, and retries with a short backoff on transient failure. `stopAudioBlackbox()` interrupts the chunk window immediately and unloads the recorder when risk resolves or the trip ends, resetting the badge to standby.
- **Mobile plate modal (`mobile/src/components/PlateScannerModal.tsx`):** uses `expo-camera` `CameraView`/`useCameraPermissions` to capture a base64 JPEG and post it to `/api/ocr/plate`, with manual plate entry and sample plates for emulators or denied camera permission. No camera image is retained by the app.
- **Mobile wiring in `App.tsx`:** shows `Vehicle Bound: <plate>` and `Audio Blackbox: Standby` / `Audio Blackbox: Recording 15s Chunk` badges, scans plates before or during a trip (a plate verified before trip start binds automatically when the next trip starts), stops the audio loop cleanly before completing a trip, and updates the privacy card summary. `mobile/app.json` declares `CAMERA`, `RECORD_AUDIO`, and `expo-camera`/`expo-av` permission text plugins.

### Voice-Activated Discreet SOS — Code-Phrase Trigger (Phase 5)

#### Code-phrase storage & normalization

- **`backend/app/code_phrase.py`:** `normalize_code_phrase` applies NFKC unicode normalization, lowercases, replaces punctuation/underscores with spaces, and collapses whitespace. `validate_code_phrase` requires 6–160 characters and 2–16 words. Phrases are stored as `sha256(f"{random_salt}:{normalized}")` with a 32-hex-character per-record salt in `code_phrase_configs` (`owner_id`, `phrase_hash`, `phrase_salt`, `word_count`, `updated_at`), scoped to the authenticated user or the anonymous (`owner_id IS NULL`) workspace. No raw phrase or raw speech transcript is persisted server-side.
- **`GET /api/users/me/code-phrase`:** returns `configured`, `is_default`, `word_count`, `updated_at`, `default_phrase` (`"remind me to water the plants"`), and `scope`; a user without a stored record is `configured: false`, `is_default: true`, `word_count: 6`.
- **`POST /api/users/me/code-phrase`:** accepts `{"code_phrase": "..."}` (aliases `phrase` / `discreet_code_phrase`), validates and normalizes, upserts the salted hash for the caller scope, logs `event=code_phrase_updated` without the phrase, and returns `configured: true`, `is_default`, `word_count`, `updated_at`, `default_phrase`, and `message`. Invalid phrases return HTTP 422.
- **Default phrase:** accounts that have never configured a phrase match the documented default `"remind me to water the plants"` (case/punctuation-insensitive).

#### Silent SOS endpoint, escalation & audit

- **`POST /api/trips/{trip_id}/silent-sos`:** accepts `{"transcript": "...", "lat": 12.97, "lng": 77.59, "silent_mode": true}` (`lat`/`lng` optional, validated ranges; `silent_mode` defaults `true`; missing/empty transcript returns 422; unknown trip returns 404; authenticated trips enforce ownership).
- **Matching:** `transcript_matches_code_phrase` normalizes the transcript the same way and scans contiguous word windows of the configured phrase's word count, comparing salted hashes in constant time with `hmac.compare_digest`. Changed casing, punctuation, filler words before/after the phrase, and speech-recognition segmentation all still match; partial phrases or unrelated chatter do not.
- **Non-match:** HTTP 200 `{"triggered": false, "silent_ack": "No reminder needed.", "sos_level": 0}` with no SOS audit event, push, or contact dispatch (only an informational `event=silent_code_phrase_no_match` server log line with trip/user IDs, never the transcript).
- **Match — Level-3 Critical SOS:** writes the structured security audit line `event=silent_code_phrase_sos trip_id=... user_id=... sos_level=3 silent_mode=... lat=... lng=...` to the `wayora.audit` logger, persists an `AuditEvent` (`event_type="silent_code_phrase_sos"`, JSON detail with `sos_level: 3`, `severity: "critical"`, `source: "voice_code_phrase"`, `silent_mode`, `lat`, `lng`, `matched: true` — never the raw transcript), records `metrics.record_alert_dispatched("high")`, triggers high-priority FCM push via `dispatch_high_priority_alert_push` and consent-gated trusted-contact dispatch via `dispatch_sos_notifications` (message includes trip ID, coordinates, and Google Maps link when lat/lng are provided), broadcasts `silent_sos_recorded` to trip WebSockets, and returns exactly `{"triggered": true, "silent_ack": "Reminder noted.", "sos_level": 3}`.
- **Data deletion:** `DELETE /api/users/me/data` also deletes the caller scope's `code_phrase_configs` row and reports `code_phrase_configs` in `deleted_counts`.

#### Mobile voice listener, zero-alarm behavior & settings card

- **`mobile/src/services/voiceCodePhrase.ts`:** loads/saves the locally stored phrase (`@wayora/mobile/discreet-code-phrase-v1`) and hands-free toggle (`@wayora/mobile/voice-guard-enabled-v1`) with AsyncStorage, defaults to `"remind me to water the plants"`, and syncs phrase updates to `POST /api/users/me/code-phrase`. It wraps optional native speech recognition (`expo-speech-recognition` registers `ExpoSpeechRecognition` / `ExpoSpeechRecognitionModule` via `expo-modules-core` `requireOptionalNativeModule`) and falls back cleanly to Test mode in Expo Go or builds without the native module, so TypeScript and manual simulation always work.
- **Continuous transcript matching:** result/partial-result events are normalized (case/punctuation-stripped, whitespace-collapsed, contiguous word-boundary substring match) with a rolling final-segment buffer so a phrase split across recognition segments still matches. Continuous listening restarts after natural `end` events with bounded backoff, and repeated live matches within `12 s` on the same trip are deduplicated. Transcripts are matched on-device only and never stored or uploaded.
- **Silent match behavior:** on a match during an active trip the service never plays a siren, flashes a red screen, or vibrates. It silently calls `POST /api/trips/{trip_id}/silent-sos` with `{transcript, lat, lng, silent_mode: true}`, starts the 15-second encrypted ambient audio blackbox (`syncAudioBlackboxForRisk(tripId, "high", {force, holdMs: 90000})` so the 1s tracker refresh cannot immediately stop it while telemetry catches up), and queues the Offline SIM SMS Fallback (`queueOfflineSmsFallback` with Level-3 high risk, trigger `offline` when `expo-network` reports disconnected or `upload_failed` when the backend is unreachable, using last-known GPS if the live fix is momentarily missing). The response's calm `silent_ack` is retained as `lastAck`.
- **`mobile/src/components/CodePhraseCard.tsx` (`Discreet Voice Guard`):** low-profile card in `App.tsx` with a personal phrase input + **Save Discreet Phrase**, **Hands-free Listening: ON/OFF** toggle (starts/stops the listener for the active trip), and a **Simulate Spoken Phrase** silent test (with **Use Current Phrase**) that runs the same dispatch path and displays only the inconspicuous confirmation `Reminder saved` (or `Nothing to remind.` when the entered transcript does not match). No siren/flash/vibration UI exists anywhere in this flow.
- **Wiring & stop handling:** `App.tsx` mounts the card for every trip state, passes the active trip ID and latest validated coordinates, and calls `stopVoiceCodePhraseListener()` before stopping tracking/audio when a trip ends. The in-app privacy card notes that Voice Guard matches on-device and never stores speech transcripts.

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
│       └── ci.yml                    # CI: backend pytest + frontend build + mobile type-check + Expo config
├── .easignore                        # Repo-root EAS exclusions (backend, frontend, DBs, vault, node_modules)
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
│   │   ├── fare_audit.py             # Traffic-aware tariff auditor, detour classifier, tamper-evident receipt
│   │   ├── ocr.py                    # Indian vehicle plate OCR, normalization & confusion repair
│   │   ├── evidence.py               # Encrypted audio evidence vault, metadata, TTL purge helpers
│   │   ├── code_phrase.py            # Discreet voice SOS phrase normalization, salted hashing & transcript matching
│   │   ├── alerts.py                 # Contact consent gate + verified SMS dispatch + push hook
│   │   ├── push.py                   # High-priority FCM HTTP v1 adapter + dry-run mode
│   │   ├── places.py                 # OSM/Overpass 24x7 safe havens + police directory + helplines (112/181/1091)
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
│   ├── tests/                        # pytest suite (geo, risk, API, auth, copilot, push, ml_rag, fare_audit, evidence_ocr, silent_sos)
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
│   ├── App.tsx                       # Trip monitor, Call 112 button, SafeHavenFareCard, privacy modal, offline fallback
│   ├── src/
│   │   ├── components/
│   │   │   ├── LocationDisclosureModal.tsx  # Play-compliant prominent disclosure + consent gate
│   │   │   ├── SafeHavenFareCard.tsx        # Nearest 24x7 safe haven, fare audit status, dispute receipt export
│   │   │   ├── PrivacyDataSafetyModal.tsx   # Play Data Safety summary + permanent deletion action
│   │   │   ├── PlateScannerModal.tsx        # expo-camera vehicle plate OCR + manual/sample entry
│   │   │   └── CodePhraseCard.tsx           # Discreet Voice Guard settings, listener toggle & silent test
│   │   ├── config/
│   │   │   └── api.ts                # Shared API_BASE_URL
│   │   └── services/
│   │       ├── locationTracker.ts    # Foreground service, adaptive GPS, jitter filter, consent gating
│   │       ├── pushNotifications.ts  # SOS channel, FCM token/register, foreground/background handlers
│   │       ├── offlineSmsFallback.ts # Network monitor, AsyncStorage queue, SIM SMS fallback + sync
│   │       ├── audioBlackbox.ts     # Risk-triggered 15s encrypted ambient audio recorder/uploader
│   │       └── voiceCodePhrase.ts   # On-device discreet code-phrase listener + silent SOS dispatch
│   ├── app.json                      # Version 1.0.0, versionCode 1, package, adaptive icon/splash, permissions
│   ├── eas.json                      # EAS build profiles: development/preview APK, production .aab
│   ├── .easignore                    # EAS exclusions for node_modules, .expo, env, keystores & build artifacts
│   ├── package.json
│   ├── package-lock.json
│   └── .env.example
├── docs/
│   ├── index.html                    # Clean GitHub Pages landing/redirect to privacy.html
│   └── privacy.html                  # Responsive static privacy policy & Google Play Data Safety page
├── Dockerfile                        # Multi-stage slim FastAPI backend image (non-root)
├── .dockerignore
├── render.yaml                       # One-click Render backend + PostgreSQL blueprint
├── netlify.toml                      # One-click Netlify React + Vite deployment (API/WS proxy headers)
├── LICENSE                           # Apache License 2.0
├── SECURITY_AND_PRIVACY.md           # Pre-pilot security & privacy checklist
├── PLAY_STORE_RELEASE.md             # Step-by-step GitHub Pages, EAS .aab & Play Console release guide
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
- The full-screen **Prominent Disclosure** is shown before any OS location dialog. Only an explicit **Accept & Continue** persists `accepted` consent in AsyncStorage and requests foreground location first, then background location. **Not Now** never requests `ACCESS_BACKGROUND_LOCATION`, and trip tracking refuses to start or continue without stored acceptance.
- Background location and the `Wayora AI Safety Monitor` foreground notification require an Android development build (`npx expo run:android`); Expo Go does not support background location.
- The GPS engine filters readings with accuracy worse than `25m`, reported stationary speed below `0.5 m/s`, or stationary drift under `5m`, and polls every `20s` on-route or `5s` when off-route/elevated-risk.

**Phase 2 — push notifications and offline SIM SMS fallback**

- On startup the app creates the high-importance Android channel `wayora_sos_alerts` (sound, custom vibration pattern, `PUBLIC` lock-screen visibility), requests notification permission, obtains the native FCM device token, and registers it at `POST /api/devices/register`. The app UI shows the live push registration status. On emulators/simulators, or when a native token is unavailable, registration falls back gracefully without crashing.
- Foreground, background, terminated, and notification-tap payloads are handled. Data-only background payloads are presented as local high-priority SOS notifications, and the last received alert is shown in the app.
- **Offline & Emergency Fallback Status** card: shows live network status (`Online` or `Offline — SIM SMS Fallback Ready`), push registration status, and inputs for an optional vehicle registration plus comma-separated trusted contacts. Tap **Save Emergency Settings** to persist them.
- Tap **Simulate Offline Off-Route Test** to test the compressed emergency SMS payload locally without disabling PC or device internet. The test uses the active trip's verified GPS fix when available (otherwise a deterministic sample pin) and forces a Level-3 high-risk fallback event. Example payload: `Wayora SOS L3 HIGH | Trip: ... | GPS: lat, lng | Map: https://maps.google.com/?q=lat,lng | Vehicle: KA01AB1234`.
- When the device is offline or a telemetry upload fails during an active Level-2/3 risk state, the app queues the fallback event in AsyncStorage and opens the device SMS composer for trusted contacts via `SMS.sendSMSAsync()`. If SMS is unavailable, the payload stays safely queued and logged. Events sync to `POST /api/trips/{trip_id}/fallback-events` when online. SMS success means the composer was handed to the messaging app — delivery is **not** verified by Wayora AI.
- **Real FCM delivery requires a native Firebase setup:** add your Android Firebase `google-services.json` to the native build (for example via `android.googleServicesFile` in `app.json` or your EAS build configuration), and set backend `FIREBASE_CREDENTIALS_JSON` to the Firebase service-account JSON. Without these, the backend runs in verified dry-run/log mode and the mobile app reports its emulator/token fallback status.

**Phase 3 — fare audit, safe havens, 112 & privacy compliance**

- **Call 112 Emergency:** the active trip monitor shows a prominent red button (`testID="call-112-emergency-button"`) that opens the phone dialer via `Linking.openURL('tel:112')`. In an emergency, press call in the dialer — Wayora AI does not place the call silently or dispatch authorities.
- **Safe Haven & Fare Audit card** (rendered during an active trip with the latest validated GPS fix, falling back to the trip origin): fetches `/api/safe-havens` for the nearest verified 24x7 hospital, police station/outpost, or 24x7 fuel station with distance, compass direction, and **Navigate to Safe Haven** (opens the Google Maps driving navigation URL). It lists official helplines `112`, `181`, and `1091`, polls the trip's `/fare-audit` receipt every 15 seconds, toggles between **Auto** and **Cab** tariff cards, shows `Fair Route` or `Potential Overcharge: +₹X`, and opens **Export Dispute Receipt** with the full receipt, SHA-256/HMAC integrity values, and a **Share / Export Receipt** action. Live fare audits update as trip telemetry arrives; the receipt labels when it falls back to the planned route because no actual-distance/telemetry data is available yet.
- **Privacy & Data Safety:** the home-screen card opens `PrivacyDataSafetyModal.tsx` covering GPS breadcrumbs, trusted contacts, vehicle plate OCR, encrypted ambient audio chunks (7-day TTL), HTTPS/WSS and at-rest encryption, the retention table, and permanent deletion. **Delete My Stored Data** asks for destructive confirmation, calls `DELETE /api/users/me/data` (including encrypted audio chunks), and shows the deletion summary. **Open Online Privacy Policy** opens `https://ruksana-ux.github.io/Wayora-AI/privacy.html` (publish `docs/privacy.html` via GitHub Pages for production).
- **Release documentation:** see [`PLAY_STORE_RELEASE.md`](PLAY_STORE_RELEASE.md) for the permission justifications, Data Safety form mapping, prominent-disclosure flow, and physical-device QA checklist.

**Phase 4 - vehicle plate OCR scanner & encrypted ambient audio blackbox**

- **Vehicle & Audio Blackbox card** and top badges show `Vehicle Bound: <plate>` / `Vehicle Bound: Not bound` and `Audio Blackbox: Standby` / `Audio Blackbox: Recording 15s Chunk`.
- Tap **Scan Vehicle Plate** to open `PlateScannerModal`: grant camera permission lazily, snap the plate (base64 JPEG posted to `POST /api/ocr/plate` with the active `trip_id`), or type a plate / tap a sample (`KA-06-AB-1234`, `KA 01 MH 9999`, `24-BH-1234-AA`) on an emulator. Valid plates bind to the active trip immediately; if scanned before starting a trip, the verified plate is stored as pending and binds automatically to the next started trip. Invalid OCR text shows a clear message without overwriting an existing binding.
- The audio blackbox starts automatically only when the tracking snapshot reports `medium` (Level-2) or `high` (Level-3) risk during an active trip: it requests microphone permission, records 15-second chunks with `expo-av`, and uploads each chunk to `POST /api/trips/{trip_id}/audio-chunks`. It stops cleanly when risk resolves or **Stop Trip** is tapped (before trip completion), and the card shows uploaded chunk count, last chunk ID, SHA-256 checksum, or the last error.
- **Permissions:** `mobile/app.json` declares `CAMERA` and `RECORD_AUDIO` plus `expo-camera` / `expo-av` permission text plugins. Camera and microphone access are requested at use time; manual plate entry works without camera, and denying microphone disables only the audio blackbox.
- **Vault & TTL:** encrypted audio chunks are written to gitignored `backend/evidence_vault/` with a 7-day TTL. Run `POST /api/evidence/purge-expired` to purge expired chunks on demand; startup, trip completion, and `DELETE /api/users/me/data` also purge automatically. Set `WAYORA_EVIDENCE_KEY` in production; leaving it unset uses an ephemeral per-process development key.
- **OCR tooling in production:** install the Tesseract binary on the host for live image OCR (`pytesseract` + Pillow are in `backend/requirements.txt`); without it, the backend still normalizes text payloads and falls back deterministically for images.

**Phase 5 - voice-activated discreet SOS ("Code-Phrase Trigger")**

- **Discreet Voice Guard card** lets the passenger customize a personal code phrase (default `remind me to water the plants`), toggle **Hands-free Listening: ON/OFF** during a ride, and run **Simulate Spoken Phrase** using typed text or **Use Current Phrase**. Saving the phrase stores it in AsyncStorage and syncs a salted hash to `POST /api/users/me/code-phrase`. Starting a trip with listening ON automatically starts matching once the trip is active; ending the trip stops the listener.
- **Zero-alarm UI:** a matched phrase does not play sirens, flash red, or vibrate. It silently requests `POST /api/trips/{trip_id}/silent-sos`, starts the encrypted 15-second ambient audio blackbox, and queues an offline SIM SMS fallback when cellular data is unreachable. The simulation test displays only the calm confirmation `Reminder saved`.
- **Speech recognition builds:** `mobile/src/services/voiceCodePhrase.ts` tries the optional native `expo-speech-recognition` module (`ExpoSpeechRecognition` / `ExpoSpeechRecognitionModule`) through `expo-modules-core`. In Expo Go or a build without that native module it reports `Voice Guard: Test mode` and manual simulation still works, so TypeScript checks and Expo Go bundles stay clean. For always-on hands-free recognition in production, build a dev client/native app with `expo-speech-recognition` linked (reusing the existing `RECORD_AUDIO` permission; on iOS add speech-recognition usage text in the native config).
- **Backend default and privacy:** unconfigured users get the default phrase `"remind me to water the plants"`. Only a salted SHA-256 hash is stored; transcripts are matched on-device and the backend stores no raw transcript in audit events or logs. A matched call escalates the trip to Level-3 Critical SOS, logs `silent_code_phrase_sos` to both the structured `wayora.audit` logger and the trip audit trail, triggers high-priority FCM push + consent-gated trusted-contact dispatch, and returns `{"triggered": true, "silent_ack": "Reminder noted.", "sos_level": 3}`. Non-matches return `triggered: false` with no SOS side effects. `DELETE /api/users/me/data` removes the stored code-phrase config.

### 4. Tests & Build

```powershell
# Backend tests (from repo root)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend type-check + production build
cd ..\frontend
npm run build

# Mobile TypeScript check + Expo config validation
cd ..\mobile
npx tsc --noEmit
npx expo config --type public

# Optional: WebSocket load benchmark and live metrics (from backend/)
cd ..\backend
.\.venv\Scripts\python.exe scripts\benchmark_ws.py --trips 10 --points 6
# With the backend running locally: GET http://localhost:8000/api/metrics
```

macOS/Linux equivalents:

```bash
cd backend && python -m pytest -v
cd frontend && npm run build
cd mobile && npx tsc --noEmit && npx expo config --type public
```

The GitHub Actions workflow in `.github/workflows/ci.yml` runs the same checks on every push and pull request to `main`: backend `pytest -q` (Python 3.12), frontend `npm ci` + `npm run build` (Node.js 20), and mobile `npm install` + `npx tsc --noEmit` + `npx expo config --type public` (Node.js 20). Backend tests total **56 passing** and include `backend/tests/test_ml_rag.py` (hybrid ML anomaly scoring, deterministic-floor fusion, local RAG advisory retrieval, grounded co-pilot citations, WebSocket GPS streaming, `/api/metrics`), `backend/tests/test_fare_audit.py` (tariff-card grounding, exact ₹ overcharge math, traffic-congestion vs. commercial-detour classification, `GET /api/trips/{trip_id}/fare-audit`, `GET /api/safe-havens` ranking/helplines, and authenticated/anonymous `DELETE /api/users/me/data`), `backend/tests/test_evidence_ocr.py` (Indian standard/Bharat-series plate normalization and OCR confusion repair, text/image/base64 OCR endpoint payloads with trip binding, encrypted audio chunk upload + SHA-256 verification with Fernet and HMAC-SHA256 stream fallback, ephemeral dev key, 7-day TTL purge via endpoint/startup/trip completion, deletion cleanup, and `.gitignore` vault exclusion), and `backend/tests/test_silent_sos.py` (hashed code-phrase configuration/defaults, normalized transcript matching with case/punctuation/chatter variations, non-matching transcript rejection with no SOS audit event, default-phrase Level-3 escalation with structured audit log + persisted `AuditEvent`, high-priority FCM push + trusted-contact dispatch spies, and code-phrase deletion cleanup).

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
| `WAYORA_EVIDENCE_KEY` | empty | Symmetric key for encrypting ambient audio evidence at rest (Fernet or authenticated HMAC-SHA256 stream via SHA-256 key derivation). Empty in local dev auto-generates an ephemeral per-process key; set a strong secret in production. |
| `EXPO_PUBLIC_API_URL` | `http://10.0.2.2:8000` | Mobile app FastAPI base URL (Android emulator host default) |
| `VITE_API_BASE` | `http://localhost:8000` (Netlify: Render URL) | Frontend REST + WebSocket base URL; set to the Render URL in `netlify.toml` or Netlify env |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | OSRM routing base URL used for planned route geometry/distance/duration |
| `OVERPASS_URL` | `https://overpass-api.de/api/interpreter` | OpenStreetMap Overpass endpoint for nearby safe havens and police directory |
| `PORT` | `8000` | Container listen port (Render injects its own value; honored by the `Dockerfile`) |

`backend/.env`, `*.db` files, and encrypted audio chunks in `backend/evidence_vault/` are git-ignored; never commit secrets, local databases, or audio evidence artifacts. RAG and metrics require **no** external API keys or extra services; the local advisory knowledge base ships in `backend/data/transit_advisories.json`.

## Google Play Store & Release Readiness

- **Public Privacy Policy & Data Safety pages (`docs/`):** `docs/privacy.html` is the responsive policy covering foreground/background location (`ACCESS_FINE_LOCATION`, `ACCESS_BACKGROUND_LOCATION`) and Prominent Disclosure compliance, adaptive polling (`20 s` on-route / `5 s` off-route or elevated risk), trusted emergency contact names/phone numbers and offline SIM SMS fallback, 15-second encrypted ambient audio chunks (`SHA-256` checksum + symmetric encryption at rest, automatic 7-day TTL deletion, instant deletion via `DELETE /api/users/me/data`), Discreet Voice Guard hashed code phrase, HTTPS/WSS in transit, and developer contact `ruksana-ux`. `docs/index.html` is a clean GitHub Pages landing/redirect to the policy. Publish both by enabling **Settings → Pages → Deploy from a branch → `main` / `/docs`**:
  - Landing page: `https://ruksana-ux.github.io/Wayora-AI/`
  - Privacy Policy URL: `https://ruksana-ux.github.io/Wayora-AI/privacy.html`
- **EAS Android packaging (`mobile/eas.json`, `mobile/app.json`):** three build profiles — `development` (internal dev-client APK), `preview` (internal standalone APK), and `production` (`"android": { "buildType": "app-bundle" }` with `autoIncrement: true` and `appVersionSource: "remote"` so Play Console `versionCode` increments per release). `mobile/app.json` sets version `1.0.0`, `android.versionCode: 1`, `android.package: "com.ruksanaux.wayoraai"`, adaptive icon + splash (`./assets/splash-icon.png`) references, and Play Store permissions (`ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION`, `ACCESS_BACKGROUND_LOCATION`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_LOCATION`, `POST_NOTIFICATIONS`, `CAMERA`, `RECORD_AUDIO`).
- **Cloud build exclusions:** root `.easignore` excludes `backend/`, `frontend/`, `.venv/`, `*.db`, `backend/evidence_vault/`, and `node_modules/`; `mobile/.easignore` excludes `node_modules/`, `.expo/`, native folders, env files, keystores, and build artifacts. `.gitignore` ignores `.env`, `*.db`, `*.jks`, `*.keystore`, `*.aab`/`*.apk`, and `evidence_vault/` so secrets, databases, signing keys, and audio evidence are never committed.
- **Build a signed `.aab`:**

```powershell
cd mobile
npm install
npx eas login
npx eas build --platform android --profile production
```

  Or run `cd mobile && npx eas login && npx eas build --platform android --profile production` from the repository root; set `EXPO_PUBLIC_API_URL` to the production HTTPS API before building. Optional direct upload: `npx eas submit --platform android --profile production`.
- **CI gates (`.github/workflows/ci.yml`):** every push and pull request to `main` runs backend `pytest -q` (all 56 tests across geo/risk/API/auth/push/ML-RAG/fare-audit/OCR-evidence/silent-SOS), frontend `npm ci` + `npm run build`, and mobile `npm install` + `npx tsc --noEmit` + `npx expo config --type public`.
- **Release guide:** see [`PLAY_STORE_RELEASE.md`](PLAY_STORE_RELEASE.md) for the GitHub Pages steps, exact EAS commands, Google Play Console Data Safety answers, Background Location disclosure video declaration, and Closed Testing track setup (including the 12-tester / 14-day requirement for new personal developer accounts).

## Safety & Privacy Disclaimer

- **Not an emergency service:** Wayora AI is a development and pilot foundation, not a certified emergency-response product.
- **Police directories are not dispatch:** Nearby police stations are sourced from OpenStreetMap/Overpass and emergency numbers come from a static directory. These are lookup aids only — they do **not** constitute direct police dispatch, and Wayora AI never automatically contacts police. Listings may be incomplete or stale; verify contact details and location independently, and call your local official emergency number directly when in danger.
- **Route deviations can be normal:** Traffic congestion, road closures, construction, and official diversions can move a vehicle outside the planned corridor. A deviation, detour ratio, or risk score is an explainable signal for a calm check-in — not proof of a scam or wrongdoing. The fare auditor likewise separates high-duration/low-extra-distance traffic delays, high congestion ratios, and documented diversions from distance inflation above 18% without justification; its receipt is a passenger dispute aid, not a legal finding or proof of criminal intent.
- **Fare-audit caveats:** Tariff cards and night-surcharge rules can be revised; verify the vehicle's official meter card, in-app fare breakup, or latest government notification. Waiting-charge rates are labelled reference assumptions because the local advisories do not fix them; tolls/fees are passed through only when itemised. The receipt's HMAC integrity signature uses the server's `JWT_SECRET`; rotate it only with awareness that older receipts will no longer verify.
- **Privacy & deletion:** `docs/privacy.html` and the in-app Privacy & Data Safety modal describe GPS breadcrumb, trusted-contact, plate OCR, encrypted ambient audio chunk, encryption, retention, and deletion practices. `DELETE /api/users/me/data` permanently deletes data for the authenticated account (or anonymous scope) and cannot be undone. Ambient audio chunks record only during Level-2/Level-3 risk alerts on an active trip, are encrypted at rest, expire after 7 days, and require microphone permission. Plate OCR accuracy is best-effort and may misread photos; manual/sample entry is provided, and camera images are processed only for OCR and not stored.
- **AI co-pilot limits:** The co-pilot translates deterministic metrics plus cited local advisories into calm guidance and never overrides safety rules, risk scores, or emergency dispatch decisions. ML anomaly scores are advisory signals that can only raise the deterministic floor; they are not proof of wrongdoing. Local transit advisories and fare cards are reference knowledge that may be revised — verify the meter card, official notification, or in-app fare breakup before relying on exact amounts.
- **Consent & delivery honesty:** Trusted contacts must accept an invitation before receiving SOS notifications; SMS delivery is reported as verified only when a configured provider confirms it. In unconfigured environments, messages are logged as not sent. Live-share links require explicit passenger consent, expire, and can be revoked.
- **Push & offline SMS honesty:** Without `FIREBASE_CREDENTIALS_JSON` the backend runs FCM in verified dry-run/log mode and never claims a push was delivered. On mobile, `SMS.sendSMSAsync()` opens the device messaging app; a handed-off composer is not proof that an SMS was actually sent or delivered. Offline fallback events are synced for audit when connectivity returns.
- **Discreet voice SOS limits:** Speech recognition is best-effort and can miss or mishear a phrase depending on microphone access, background restrictions, accent, or ambient noise; the silent in-app test verifies dispatch logic but cannot guarantee real-world recognition. Choosing the default phrase or a common phrase risks accidental triggering by nearby conversation; choose a unique personal phrase and keep an alternative emergency action available. In builds without the native speech-recognition module (for example Expo Go), hands-free listening is unavailable and only manual simulation works. A matched phrase triggers configured contact/push adapters and a backend Level-3 audit event — it is not a guaranteed human response or police dispatch.
- **Before real-user pilots:** Complete the checklist in [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md), including HTTPS/WSS, secrets management, data retention, and legal review for each launch region.

## License

Licensed under the [Apache License 2.0](LICENSE). Copyright 2026 ruksana-ux.
