# Google Play Store Release & Data Safety Guide (Phase 6)

Step-by-step guide to publish the Wayora AI Android app as a signed `.aab` through Expo EAS
and Google Play Console.

- **App name:** Wayora AI
- **Android package:** `com.ruksanaux.wayoraai` (`mobile/app.json`)
- **Version:** `1.0.0`, baseline `android.versionCode: 1` (production EAS builds auto-increment `versionCode`)
- **Landing page:** `https://ruksana-ux.github.io/Wayora-AI/` (`docs/index.html` redirects to the policy)
- **Privacy Policy URL:** `https://ruksana-ux.github.io/Wayora-AI/privacy.html` (`docs/privacy.html`)
- **Data deletion endpoint:** `DELETE /api/users/me/data`
- **Target SDK:** Expo SDK 58 (`mobile/package.json`); EAS profiles in `mobile/eas.json`
- **Developer / maintainer:** [`ruksana-ux`](https://github.com/ruksana-ux)
- **Effective date:** 31 December 2026

---

## 1. Publish the Privacy Policy with GitHub Pages

1. Open the repository: <https://github.com/ruksana-ux/Wayora-AI>.
2. Go to **Settings → Pages**.
3. Under **Build and deployment**, set **Source** to **Deploy from a branch**.
4. Select branch **`main`** and folder **`/docs`**, then click **Save**.
5. Wait for the Pages deployment to finish (usually 1–2 minutes), then verify both URLs load publicly:
   - `https://ruksana-ux.github.io/Wayora-AI/` — clean landing page that redirects to the policy.
   - `https://ruksana-ux.github.io/Wayora-AI/privacy.html` — the full Privacy Policy & Data Safety page.
6. Use `https://ruksana-ux.github.io/Wayora-AI/privacy.html` in Play Console → **App content → Privacy policy** and in the Data Safety deletion-request field.

The policy explicitly covers: foreground/background location (`ACCESS_FINE_LOCATION`,
`ACCESS_BACKGROUND_LOCATION`), Prominent Disclosure compliance, adaptive polling (`20 s` on-route /
`5 s` off-route or elevated risk), trusted emergency contact names/phone numbers and offline SIM SMS
fallback, 15-second encrypted ambient audio chunks (`SHA-256` checksum + symmetric encryption at
rest, automatic 7-day TTL deletion, immediate deletion via `DELETE /api/users/me/data`),
Discreet Voice Guard hashed code phrase, HTTPS/WSS in transit, and developer contact `ruksana-ux`.
The in-app **Privacy & Data Safety** modal mirrors the same disclosures.

> Alternative: if you later deploy the policy to a custom domain, update the URL in Play Console,
> `mobile/src/components/PrivacyDataSafetyModal.tsx` (`PRIVACY_POLICY_URL`), and `README.md`.

---

## 2. Configure a Production API URL

Production builds must never point at a local emulator host such as `http://10.0.2.2:8000` or HTTP.

1. Deploy the backend over **HTTPS/WSS** (for example Render) with production `DATABASE_URL`,
   strong `JWT_SECRET`, and strong `WAYORA_EVIDENCE_KEY`.
2. Set the production API base URL for EAS builds before building (for example in the EAS dashboard
   or with EAS environment variables):

```powershell
cd mobile
npx eas login
npx eas env:create --name EXPO_PUBLIC_API_URL --value "https://<your-production-api>" --environment production --visibility plaintext
```

`EXPO_PUBLIC_API_URL` is embedded in the app bundle at build time; it must be an `https://` URL.

---

## 3. Build a Signed Android App Bundle (`.aab`) with EAS

`mobile/eas.json` defines three profiles:

| Profile | Distribution | Android output | Use |
| --- | --- | --- | --- |
| `development` | Internal | APK | Dev client build with native modules (including optional `expo-speech-recognition` if linked) |
| `preview` | Internal | Standalone APK | QA / physical-device testing without a dev client |
| `production` | Store | **Android App Bundle (`.aab`)** | Google Play Console releases; `autoIncrement: true` increments `versionCode` on each build |

Exact commands (run from the repository root):

```powershell
cd mobile
npm install
npx eas login
npx eas build --platform android --profile production
```

Or as a single chained command:

```bash
cd mobile && npx eas login && npx eas build --platform android --profile production
```

- The first build prompts to link/create the EAS project (`npx eas init` can also be run explicitly).
- **Signing:** let EAS generate and manage the Android keystore when prompted (recommended), or
  upload your own with `npx eas credentials --platform android`. Never commit `*.jks`,
  `*.keystore`, or credentials to git; `.gitignore` and `.easignore` exclude them.
- **Auto-increment:** `production` has `"autoIncrement": true` and the CLI uses
  `appVersionSource: "remote"`, so EAS increments the remote Android `versionCode` for each
  production build. `mobile/app.json` carries the `version` (`1.0.0`) and baseline `versionCode` (`1`).
- When the build finishes, download the signed `.aab` from the EAS build page (or submit it
  directly; see below).
- **Testing builds:** `npx eas build --platform android --profile preview` builds an installable
  internal APK; `npx eas build --platform android --profile development` builds a development client.
- **Excluded from cloud uploads:** root `.easignore` excludes `backend/`, `frontend/`, `.venv/`,
  `*.db`, `backend/evidence_vault/`, and `node_modules/`; `mobile/.easignore` excludes
  `node_modules/`, `.expo/`, native folders, env files, keystores, and build artifacts.
- **Optional direct submission:** configure a Google Play service-account JSON for Play Console API
  access, then run:

```bash
cd mobile && npx eas submit --platform android --profile production
```

Or upload the downloaded `.aab` manually in Play Console → **Closed testing → Create release**.

---

## 4. Google Play Console Checklist

### 4.1 Create the app and store listing

- [ ] **All apps → Create app:** name `Wayora AI`, default language, App (not game), Free.
- [ ] **Store listing:** app name, short description, full description, 512×512 high-res icon,
      1024×500 feature graphic, phone screenshots, category (Maps & Navigation or Travel & Local),
      contact email, and privacy policy URL
      `https://ruksana-ux.github.io/Wayora-AI/privacy.html`.
- [ ] **App content → Privacy policy:** paste the live policy URL.
- [ ] **App content → Ads:** No ads / no advertising ID.
- [ ] **App content → Content rating:** complete questionnaire (adult transit-safety utility;
      no user-generated content, no ads, no purchases).
- [ ] **App content → Target audience:** adults (18+); not designed for families.
- [ ] **App content → Government / financial / health apps:** No for all.
- [ ] **App content → Data deletion:** provide
      `DELETE /api/users/me/data` and the in-app path (Privacy & Data Safety → Delete My Stored Data)
      plus the policy URL.

### 4.2 Data Safety form answers

Answer according to the production backend you ship; keep this consistent with
`docs/privacy.html` and the in-app Privacy & Data Safety modal.

| Play Console category | Collected? | Shared? | Optional / required | Purposes | Notes |
| --- | --- | --- | --- | --- | --- |
| **Location → Approximate location** | Yes | User-directed only (live share/SOS to chosen contacts; routing/directory providers) | Required for core trip monitoring; app still installs without starting a trip | App functionality, Safety | Coarse location context. |
| **Location → Precise location** | Yes | User-directed only | Required for core trip monitoring | App functionality, Safety | Foreground + background GPS breadcrumbs while a trip is active; rolling 30-point in-memory buffer cleared when trip ends; stored trip/audit records up to 90 days. |
| **Personal info → Name** | Yes (optional) | No | Optional | Account management | Only if the user registers. |
| **Personal info → Email address** | Yes (optional) | No | Optional | Account management, App functionality | Only if the user registers for login. |
| **Contacts** | Yes (optional) | User-directed only | Optional | App functionality, Safety | Trusted emergency contact names/phone numbers typed manually; no address-book access. Shared only via user-triggered SOS/alert or the device SMS composer. |
| **Audio files** | Yes (conditional) | No | Optional | App functionality, Safety | 15-second ambient audio chunks only during Level-2/Level-3 risk alerts on an active trip; encrypted at rest, SHA-256 checksum, automatic 7-day TTL deletion, deleted immediately via `DELETE /api/users/me/data`; never shared. Voice code phrase is matched on-device; only a salted hash is stored. |
| **Photos & videos** | No (camera image processed ephemerally for OCR) | No | Optional | App functionality, Safety | Photo is not stored; only normalized vehicle plate bound to the trip. No photo-library access. |
| **App activity → Other in-app actions** | Yes | No | Required for core trip safety | App functionality, Safety | Trips, route/audit events, fare-audit receipts, deletion events. |
| **Device or other IDs** | Yes (optional) | Service provider only (FCM) | Optional | App functionality, Safety | Push device token when notifications are enabled; deleted with data/account. |
| **Messages, Files & docs, Calendar, Web browsing, Health, Financial, Crash logs, Diagnostics** | No | — | — | — | No SMS inbox read, file access, ads, or crash analytics SDK. Offline SMS opens the system composer. |

**Security & privacy practices:**

- [ ] **Data encrypted in transit?** **Yes** — production REST uses HTTPS/TLS and live trip stream uses WSS/TLS.
- [ ] **Data encrypted at rest?** **Yes for ambient audio evidence** (Fernet or authenticated
      HMAC-SHA256 stream cipher using `WAYORA_EVIDENCE_KEY`) and passwords (salted `scrypt` hashes);
      describe the managed database host's disk encryption accurately.
- [ ] **Users can request data deletion?** **Yes** — in-app **Privacy & Data Safety → Delete My Stored
      Data** and `DELETE /api/users/me/data`; policy URL above explains the steps.
- [ ] **Independent security review?** No (unless commissioned before release).
- [ ] **Committed to Play Families policy?** No (adults-only app).
- [ ] **Data types declared in the policy:** confirm location (foreground/background + adaptive 20 s/5 s polling), contacts/offline SIM SMS fallback, encrypted 15-second audio chunks (SHA-256, symmetric at-rest encryption, automatic 7-day TTL, instant `DELETE /api/users/me/data`), HTTPS/WSS, and developer contact `ruksana-ux` are visible on `docs/privacy.html`.

### 4.3 Background Location declaration & disclosure video

1. Complete Play Console → **App content → Location permissions** (or the Background Location
   declaration prompt when uploading the `.aab`).
2. Select that the app uses **background location** (`ACCESS_BACKGROUND_LOCATION`) for core
   functionality: continuous trip route monitoring while the app is backgrounded/closed so
   deviation alerts, trusted-contact safety updates, and SOS escalation keep working.
3. Explain the Prominent Disclosure flow (`LocationDisclosureModal.tsx`): the disclosure appears
   before any OS location dialog; **Not Now** never requests background location; **Accept &
   Continue** requests foreground first, then background; the persistent **Wayora AI Safety
   Monitor** foreground-service notification stays visible and the user can stop the trip anytime.
4. Attach a short unlisted YouTube (or approved link) **screen recording** on a real device showing:
   - Fresh install → full-screen Prominent Disclosure before any OS location prompt.
   - Tap **Not Now** → no location permission dialogs appear (optional but persuasive).
   - Relaunch → **Accept & Continue** → foreground location prompt → background location prompt.
   - Start a trip → persistent foreground-service notification appears; show GPS monitoring /
     `20 s` on-route / `5 s` off-route behavior and the red **Call 112 Emergency** button.
   - Stop trip → notification disappears.
5. Also declare camera and microphone usage accurately: camera requested only on **Scan Vehicle
   Plate** (plate OCR; photo not stored), microphone requested for the encrypted audio blackbox
   during Level-2/Level-3 risk alerts and optional on-device Discreet Voice Guard speech recognition.

### 4.4 Closed Testing track setup

1. Upload the signed `.aab` first to **Testing → Internal testing** (fast self-check), install via
   the opt-in link, and run the physical-device QA below.
2. Go to **Testing → Closed testing → Create track** (name it e.g. `Closed alpha`).
3. **Testers:** create an email list (or use a Google Group) and add tester emails. Share the
   track's **opt-in URL** with testers; each tester must open it, accept the invite, and install the
   app from Google Play.
4. **Create release:** upload the production `.aab`, enter release name (`1.0.0 (1)` or the
   EAS-incremented versionCode), add release notes, and roll out to the closed track.
5. **New personal developer accounts:** Google Play requires at least **12 testers opted in for 14
   continuous days** on a closed track before you can apply for production access. Keep the track
   active for the full 14-day period, review feedback and the pre-launch report, then apply for
   production access in the Play Console dashboard.
6. After testing and any fixes, promote the verified bundle to **Open testing** and then
   **Production**, complete the final review, and roll out.

---

## 5. Pre-Submission Verification

Run these from the repository root before tagging a release build:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q

cd ..\frontend
npm run build

cd ..\mobile
npx tsc --noEmit
npx expo config --type public
```

Expected: backend **56 passed**, frontend production build succeeds, mobile TypeScript passes, and
`npx expo config --type public` prints the resolved config with:
- `version: 1.0.0`
- `android.package: com.ruksanaux.wayoraai`
- `android.versionCode: 1`
- `splash` referencing `./assets/splash-icon.png`
- adaptive icon references (`foregroundImage`, `backgroundImage`, `monochromeImage`)
- Android permissions: `ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION`,
  `ACCESS_BACKGROUND_LOCATION`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_LOCATION`,
  `POST_NOTIFICATIONS`, `CAMERA`, `RECORD_AUDIO`.

CI (`.github/workflows/ci.yml`) runs on every push and pull request to `main`: backend `pytest -q`,
frontend `npm ci` + `npm run build`, mobile `npm install` + `npx tsc --noEmit` +
`npx expo config --type public`.

### Physical-device QA checklist (signed release build)

- [ ] Fresh install shows the Prominent Disclosure before any OS location prompt; **Not Now**
      triggers zero location prompts including no `ACCESS_BACKGROUND_LOCATION` request.
- [ ] **Accept & Continue** requests foreground location first, then background; denying either
      blocks trip monitoring with a clear message.
- [ ] Active trip shows the persistent `Wayora AI Safety Monitor` notification; GPS polls about
      every `20 s` on-route and `5 s` off-route/elevated-risk; **Stop Trip** ends monitoring.
- [ ] **Call 112 Emergency** opens the dialer prefilled with `112`.
- [ ] Camera plate scan works or manual/sample entry works when permission is denied; photo is
      not stored; normalized plate binds to the trip.
- [ ] During simulated Level-2/Level-3 risk, encrypted 15-second audio chunks upload, display
      SHA-256 checksums, and stop when risk clears or trip ends; `backend/evidence_vault/` holds
      only ciphertext; 7-day TTL purge and `DELETE /api/users/me/data` remove chunks.
- [ ] Discreet Voice Guard: customize phrase, toggle hands-free listening, run **Simulate Spoken
      Phrase** and confirm only `Reminder saved` is shown; matched phrase triggers silent Level-3
      SOS with no siren, red flash, or vibration.
- [ ] **Privacy & Data Safety** opens the modal with matching disclosures and **Open Online Privacy
      Policy** opens `https://ruksana-ux.github.io/Wayora-AI/privacy.html`; **Delete My Stored Data**
      confirms and deletes trips, contacts, audit events, audio chunks, hashed code-phrase config,
      push tokens, and account.
- [ ] Offline SMS fallback opens the system messaging composer with trip ID, GPS, map pin,
      optional vehicle registration, and risk level; queued fallback syncs when back online.
- [ ] Push notifications arrive with Firebase configured; without credentials the app reports
      dry-run status honestly and never claims delivery.

---

## 6. Honest Limitations to Disclose

- **Not an emergency service:** Wayora AI does not dispatch police, fire, or medical services;
  **Call 112** opens the dialer for the user to press call. Safe-haven/helpline data is directory
  lookup only and may be incomplete or stale.
- **Delivery honesty:** Without Firebase/Twilio credentials, push/SMS dispatch is verified
  dry-run/log-only. `SMS.sendSMSAsync()` opens the device messaging app; delivery is not verified.
- **Audio blackbox:** records only 15-second encrypted chunks during Level-2/Level-3 risk on an
  active trip; requires microphone permission; 7-day TTL; not continuous recording; not shared
  with contacts or returned by the public API.
- **Voice recognition:** best-effort and may miss or mishear a phrase; choose a unique phrase and
  keep an alternative emergency action. In Expo Go or builds without the native speech-recognition
  module, hands-free listening reports Test mode and manual simulation still works.
- **Fare/route signals:** route deviations and fare-padding classifications are explainable
  passenger aids, not proof of wrongdoing or legal findings.
