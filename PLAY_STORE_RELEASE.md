# Google Play Release &amp; Data Safety Compliance — Wayora AI Mobile (Phase 3)

This document maps the Wayora AI Android app (`com.ruksanaux.wayoraai`) to Google Play's
prominent-disclosure, background-location, and Data Safety requirements, and provides the
release checklist for the Phase 3 build.

- **App name:** Wayora AI
- **Android package:** `com.ruksanaux.wayoraai`
- **Expo config version:** `0.1.0` (`mobile/app.json`)
- **Privacy Policy URL:** `https://ruksana-ux.github.io/Wayora-AI/privacy.html` (source: `docs/privacy.html`)
- **Data deletion endpoint:** `DELETE /api/users/me/data`
- **Effective date:** 31 December 2026

---

## 1. Phase 3 release highlights

- **Traffic-aware fare auditor &amp; tamper-evident receipt:** `GET /api/trips/{trip_id}/fare-audit`
  returns a **Trip Fare &amp; Route Audit Receipt** grounded in the local Karnataka/Bengaluru
  tariff advisories (`backend/data/transit_advisories.json` via `app.rag`). It separates
  legitimate traffic/roadblock delays from commercial fare-padding detours (distance inflation
  above 18% without traffic/diversion justification), computes exact expected vs. actual fare
  and ₹ overcharge, and signs the receipt with SHA-256 + HMAC-SHA256.
- **24x7 Safe Havens + one-tap 112:** `GET /api/safe-havens` ranks nearby verified 24x7
  hospitals, police stations/outposts, and 24x7 fuel stations by priority and distance, with
  distance, compass direction, and Google Maps driving navigation links. Official Indian
  helplines `112`, `181`, and `1091` are returned alongside. The active trip screen shows a
  prominent red **Call 112 Emergency** button (`Linking.openURL('tel:112')`) and a
  `SafeHavenFareCard` with **Navigate to Safe Haven**, live fare status
  (`Fair Route` / `Potential Overcharge: +₹X`), and **Export Dispute Receipt**.
- **Privacy &amp; Data Safety in-app + static policy:** `mobile/src/components/PrivacyDataSafetyModal.tsx`
  mirrors the responsive static `docs/privacy.html`: GPS breadcrumbs, trusted contacts, future
  encrypted audio clips, HTTPS/WSS encryption, retention limits (30-point rolling in-memory
  buffer cleared at trip end; 90-day stored record retention), and permanent deletion via
  `DELETE /api/users/me/data`.
- **Strict background-location gating:** `LocationDisclosureModal.tsx` only requests
  `ACCESS_BACKGROUND_LOCATION` after an explicit **Accept &amp; Continue** press.
  `locationTracker.ts` refuses to start or continue background monitoring without a stored
  `accepted` consent record.
- **GPS jitter filtering &amp; adaptive polling:** readings with accuracy worse than `25 m`,
  reported stationary speed below `0.5 m/s`, or movement under `5 m` are rejected. Polling runs
  every `20 s` on-route and `5 s` off-route or at elevated risk.
- **Permanent data deletion:** authenticated `DELETE /api/users/me/data` deletes only that
  account's trips, trusted contacts, trip shares, audit events, push tokens, and user account;
  anonymous requests delete only anonymous records. In-memory live trip caches are cleared.

---

## 2. Android permissions and justifications

Declared in `mobile/app.json` (`expo.android.permissions` + `expo-location` plugin):

| Permission | Why the app needs it | User-facing gate |
| --- | --- | --- |
| `ACCESS_FINE_LOCATION` | Precise GPS is required to audit live position against the planned route corridor, compute deviation/stop alerts, generate fare-audit receipts, find nearby safe havens, and share verified coordinates during SOS. | Full-screen Prominent Disclosure **Accept &amp; Continue** → Android foreground location dialog. |
| `ACCESS_COARSE_LOCATION` | Approximate location context and Android permission pairing; supports degraded location when fine location is unavailable. | Requested together with fine location after disclosure acceptance. |
| `ACCESS_BACKGROUND_LOCATION` | Ongoing trip monitoring while the app is backgrounded or closed, so route-deviation alerts, trusted-contact safety updates, and SOS escalation continue during an active trip. | Requested **only** after explicit acceptance of the Prominent Disclosure. `Not Now` never triggers this prompt. `startTripTracking()` and `handleBackgroundLocation()` also re-check stored consent. |
| `FOREGROUND_SERVICE` | Runs the persistent "Wayora AI Safety Monitor" foreground service that keeps trip monitoring alive and visible to the user. | Visible ongoing notification while monitoring is active; user can stop the trip at any time. |
| `FOREGROUND_SERVICE_LOCATION` | Android 14+ requires a typed foreground service for location access; required for the location foreground service. | Same visible ongoing notification and active-trip control. |
| `POST_NOTIFICATIONS` | Android 13+ runtime permission for the high-importance `wayora_sos_alerts` channel (SOS/safety alerts) and foreground-service monitoring notification. | Requested by the app with graceful fallback if denied; push registration status is shown in-app. |

**Not requested in this release:** microphone / audio recording, device address book contacts
(contacts are typed manually), camera, photos/files, SMS read/send permissions (the offline
fallback opens the system SMS composer), and advertising ID.

---

## 3. Prominent disclosure &amp; consent flow

Implemented in `mobile/src/components/LocationDisclosureModal.tsx`:

1. On first launch (and whenever consent is not yet stored), a full-screen modal displays the
   **Prominent Disclosure** before any OS location permission dialog:
   > “Wayora AI collects location data to monitor your trip route for unexpected deviations and
   > share live safety updates with your trusted contacts, even when the app is closed or not in
   > use.”
2. The disclosure also explains that background location is optional, that monitoring can be
   stopped at any time, that GPS breadcrumbs are retained only briefly, and that data can be
   deleted permanently.
3. Two explicit choices are offered:
   - **Accept &amp; Continue** — records `status: "accepted"` under
     `@wayora/location-disclosure-consent-v1` in AsyncStorage, then requests foreground location
     first and background location second.
   - **Not Now** — records `status: "not_now"` and requests **no** OS location permission. It
     never triggers `requestBackgroundPermissionsAsync()`.
4. `isBackgroundLocationAllowed()` and `hasAcceptedLocationDisclosure()` enforce that only a
   stored `accepted` status can pass; viewing or dismissing the modal does not satisfy the gate.
5. `startTripTracking()` in `mobile/src/services/locationTracker.ts` throws a clear error if
   accepted consent is missing, and the background location task returns early without an
   `accepted` consent record — even if Android permissions were granted previously.
6. The in-app **Privacy &amp; Data Safety** card and modal (`PrivacyDataSafetyModal.tsx`) expose
   the policy summary, a link to the hosted policy, and the **Delete My Stored Data** action
   (`DELETE /api/users/me/data`) with an explicit destructive confirmation.

**Play Console declaration:** complete the **Location permissions** declaration with the
core-functionality justification above, attach a short screen recording of the disclosure flow,
and confirm background location is essential to the safety-monitoring feature.

---

## 4. Google Play Data Safety form mapping

> Answer the Play Console questionnaire to match the production deployment you submit. If a
> backend integration is not configured (for example Firebase FCM or Twilio), keep those
> integrations in their documented dry-run/log mode and keep the form consistent with what the
> shipped build actually does.

### Data types

| Play Console data type | Collected? | Shared? | Processed ephemerally? | Required or optional? | Purpose(s) | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| **Location → Approximate location** | Yes | User-directed only | Routing/directory lookups | Required for core trip safety | App functionality, Safety | Used with coarse location context for trip monitoring and safe-haven lookup. |
| **Location → Precise location** | Yes | User-directed only | Routing/directory lookups | Required for core trip safety (optional to install/use without starting a trip) | App functionality, Safety | GPS points stream over HTTPS/WSS; rolling in-memory buffer of last 30 points cleared at trip end. Shared with contacts only through user-consented live share/SOS, and transiently with OSRM/OpenStreetMap for routing/directory requests. |
| **Personal info → Name** | Yes (optional) | No | No | Optional | Account management | Only if the user registers an account. |
| **Personal info → Email addresses** | Yes (optional) | No | No | Optional | Account management, App functionality | Only if the user registers an account; also may be used for account login. |
| **Contacts** | Yes (optional) | User-directed only | No | Optional | App functionality, Safety | Trusted contact name and phone number typed manually by the user. No device address-book access. Shared with the user's chosen contacts only when the user sends an SOS/alert or via the device SMS composer. |
| **App activity → Other in-app actions** | Yes | No | No | Required for core trip safety | App functionality, Safety | Trip records, audit events (deviation, SOS, share, offline fallback), and fare-audit receipts. |
| **Device or other IDs** | Yes (optional) | Service provider only | No | Optional | App functionality, Safety | Firebase Cloud Messaging push token, stored for notification delivery when notifications are enabled; deleted with the account/data. |
| **Audio files / Voice recordings** | **No** (this release) | — | — | — | — | Not recorded or collected. If opt-in encrypted audio clips are introduced later, update this policy and the Data Safety form before release. |
| Financial info, Health &amp; fitness, Messages, Photos &amp; videos, Files &amp; docs, Calendar, Web browsing, Crash logs, Diagnostics | **No** | — | — | — | — | No payment processing, health sensors, SMS reading, media access, or crash analytics SDK in this release. |

### Security &amp; deletion practices

| Play Console question | Answer for Phase 3 |
| --- | --- |
| Is all data encrypted in transit? | **Yes** — production API uses HTTPS (TLS) and live trip stream uses WSS (TLS). Local emulator HTTP development hosts are never for public release. |
| Do you provide a way for users to request that their data be deleted? | **Yes** — in-app **Privacy &amp; Data Safety → Delete My Stored Data** and `DELETE /api/users/me/data`. |
| Data deletion request URL (if requested by Play Console) | `https://ruksana-ux.github.io/Wayora-AI/privacy.html` (contains deletion instructions) or `https://github.com/ruksana-ux/Wayora-AI/issues` for manual requests. |
| Is data encrypted at rest? | Application-level secrets and passwords are hashed (`scrypt`); rely on the managed PostgreSQL/SQLite host's disk encryption for stored records. State honestly what the deployed host provides. |
| Independent security review? | No (unless one is commissioned before release). |
| Families / Designed for Families? | No — intended for adult passengers, not children. |
| Ads / Advertising ID? | No ads and no advertising ID. |
| Committed to Play Families policy? | No (not a families app). |

### Data retention summary (for policy consistency)

| Data | Retention |
| --- | --- |
| Live GPS telemetry buffer | Rolling in-memory buffer of the last **30 points** per active trip; cleared when the trip ends/completes. |
| Stored trips, route geometry, audit events, trusted contacts, share links, push tokens | Up to **90 days** in pilot deployments, then deleted; or immediately on request. |
| Live-share links | Expire at the chosen duration; revocable at any time. |
| On-device AsyncStorage settings | Until cleared by the user, data deletion, or app uninstall. |
| Audio clips | Not collected in this release. |
| Backups | Expire under the same documented retention window. |

---

## 5. Release checklist

### Automated gates (must pass before tagging a build)

- [ ] Backend tests: `cd backend && .\.venv\Scripts\python.exe -m pytest -q` → **46 passed**
      (includes `backend/tests/test_fare_audit.py` for tariff/overcharge math, traffic vs.
      commercial detour classification, `GET /api/safe-havens`, and `DELETE /api/users/me/data`).
- [ ] Frontend production build: `cd frontend && npm run build` → passes.
- [ ] Mobile TypeScript: `cd mobile && npx tsc --noEmit` → passes with `strict: true`.
- [ ] CI workflow `.github/workflows/ci.yml` is green on the release commit.

### Hosting &amp; store configuration

- [ ] Enable GitHub Pages for the repository (`Settings → Pages → Deploy from a branch → main →
      /docs`) and confirm `https://ruksana-ux.github.io/Wayora-AI/privacy.html` loads and is
      public.
- [ ] In Play Console → **App content → Privacy policy**, enter
      `https://ruksana-ux.github.io/Wayora-AI/privacy.html`.
- [ ] Complete **Data safety** using the mapping in Section 4; make sure every answer matches the
      production backend configuration.
- [ ] Complete **Data deletion** instructions (in-app path + endpoint + policy URL).
- [ ] Complete **Location permissions** declaration with the background-location justification
      and attach the disclosure screen recording.
- [ ] Complete **Content rating**, **Target audience** (adults), **Ads** (No), and declare that
      the app is **not** a government app or financial/health app.
- [ ] Store listing: description, screenshots/screen recording showing the prominent disclosure,
      Call 112 button, safe-haven card, fare-audit receipt, and privacy modal. Include the
      safety disclaimer that Wayora AI is not an emergency dispatch service and that directory
      listings can be stale.

### Physical-device QA (Android)

- [ ] **Fresh install disclosure:** no OS location dialog appears before the full-screen
      Prominent Disclosure. `Not Now` results in zero location permission prompts, including no
      `ACCESS_BACKGROUND_LOCATION` prompt.
- [ ] **Accept &amp; Continue:** Android foreground location prompt appears first; background
      location prompt appears next. Denying either keeps permissions denied and blocks trip
      monitoring with a clear message.
- [ ] **Consent enforcement:** after revoking consent (or with no stored acceptance), starting a
      trip cannot start background monitoring, and the background task does not upload points.
- [ ] **Foreground service:** starting a trip shows the ongoing `Wayora AI Safety Monitor`
      notification. Ending the trip stops the notification and clears the live buffer.
- [ ] **GPS filtering &amp; polling:** inaccurate readings (`accuracy > 25 m`) and stationary
      jitter (`speed < 0.5 m/s`, movement `< 5 m`) are not uploaded; on-route polling is about
      `20 s`, off-route/elevated-risk polling is about `5 s`.
- [ ] **One-tap 112:** the active trip screen shows the red **Call 112 Emergency** button; tapping
      it opens the phone dialer prefilled with `112` (`tel:112`).
- [ ] **Safe Haven &amp; Fare Audit card:** nearest verified 24x7 safe haven is displayed with
      distance, direction, and verification note; **Navigate to Safe Haven** opens Google Maps
      driving directions; additional havens are selectable; helplines `112`, `181`, `1091` are
      listed.
- [ ] **Live fare audit:** Auto/Cab toggle updates the receipt; shows `Fair Route` or
      `Potential Overcharge: +₹X`; **Refresh Audit** updates; **Export Dispute Receipt** opens the
      full receipt with SHA-256 and HMAC-SHA256 integrity values; **Share / Export Receipt**
      opens the native share sheet.
- [ ] **Privacy &amp; Data Safety:** card and modal open from the home screen; content covers GPS
      breadcrumbs, trusted contacts, future encrypted audio clips, HTTPS/WSS, retention limits,
      and deletion; **Open Online Privacy Policy** opens the hosted `docs/privacy.html`.
- [ ] **Permanent deletion:** **Delete My Stored Data** shows a destructive confirmation, calls
      `DELETE /api/users/me/data`, and displays the deletion summary. Verify `/api/auth/me` returns
      `401` for the deleted account token and trips/share links are gone.
- [ ] **Push notifications:** with Firebase configured, verify high-priority `wayora_sos_alerts`
      delivery for foreground/background/terminated states; without credentials, confirm the app
      reports registration/dry-run status honestly and never claims delivery.
- [ ] **Offline SMS fallback:** enable airplane mode during an active high-risk scenario, confirm
      the SMS composer opens with the compact payload (trip ID, GPS, map pin, vehicle
      registration, risk level), and confirm the queued event syncs to
      `POST /api/trips/{trip_id}/fallback-events` when back online.

### Build &amp; submission

- [ ] Set production `EXPO_PUBLIC_API_URL` to the HTTPS Render backend (never a local HTTP host).
- [ ] Confirm backend production uses HTTPS/WSS, a strong `JWT_SECRET`, and the production
      database URL.
- [ ] Build a release Android App Bundle (`.aab`) with your EAS/local build pipeline, upload to
      the Play Console internal testing track, and re-run the physical-device QA checklist on the
      signed release artifact.
- [ ] Promote from internal testing → closed/open testing → production after the checklist is
      complete.

---

## 6. Honest limitations to disclose

- **Not an emergency service:** Wayora AI does not dispatch police, fire, or medical services.
  The **Call 112** button opens the device dialer; the user must press call. Safe-haven and
  helpline data is directory lookup only and may be incomplete or stale.
- **Fare cards can change:** tariff references are grounded in the local advisory knowledge base
  and can be revised. The receipt is an explainable passenger audit aid, not proof of criminal
  intent or a legal finding. Verify the meter card or in-app fare breakup.
- **Traffic justification is heuristic:** a high congestion ratio, high duration increase, or a
  documented diversion classifies a detour as legitimate traffic delay; distance inflation above
  18% without that justification is flagged as potential commercial fare padding.
- **Push/SMS delivery honesty:** pushes are verified dry-run/log-only without Firebase
  credentials. `SMS.sendSMSAsync()` hands the message to the device messaging app; delivery is
  not verified by Wayora AI.
- **Audio:** not recorded in this release. Any future audio evidence feature must be opt-in,
  encrypted, short-retention, deletable, and reflected here and in `docs/privacy.html` before
  release.
