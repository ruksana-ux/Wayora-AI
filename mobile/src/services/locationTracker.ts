import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';
import { API_BASE_URL } from '../config/api';
import {
  getLocationConsent,
  isBackgroundLocationAllowed,
} from '../components/LocationDisclosureModal';
import { handleTelemetryUploadFailure } from './offlineSmsFallback';

export { API_BASE_URL };

export const BACKGROUND_LOCATION_TASK = 'wayora-background-location';

export const FOREGROUND_NOTIFICATION_TITLE = 'Wayora AI Safety Monitor';
export const FOREGROUND_NOTIFICATION_BODY = 'Wayora AI is actively monitoring your route';

export const MAX_ACCURACY_METERS = 25;
export const MIN_MOVEMENT_METERS = 5;
export const MIN_STATIONARY_SPEED_MPS = 0.5;
export const ON_ROUTE_INTERVAL_MS = 20_000;
export const HIGH_PRECISION_INTERVAL_MS = 5_000;
export const OFF_ROUTE_THRESHOLD_METERS = 120;
export const ELEVATED_RISK_SCORE = 35;

const EARTH_RADIUS_METERS = 6_371_000;
const ACTIVE_TRIP_STORAGE_KEY = '@wayora/mobile/active-trip-id';
const LAST_ACCEPTED_POINT_KEY = '@wayora/mobile/last-accepted-point';
const TRACKING_SNAPSHOT_KEY = '@wayora/mobile/tracking-snapshot-v1';

export type TrackingMode = 'on_route' | 'high_precision';

export interface ValidatedLocation {
  lat: number;
  lng: number;
  speed: number;
  accuracy: number;
  timestamp: string;
}

export interface TelemetryResponse {
  type?: string;
  trip_id?: string;
  risk_score?: number;
  risk_level?: 'low' | 'medium' | 'high';
  deviation_m?: number;
  persistent_deviation?: boolean;
  consecutive_deviations?: number;
  reasons?: string[];
  message?: string;
}

export interface TrackingSnapshot {
  active: boolean;
  tripId: string | null;
  mode: TrackingMode;
  intervalMs: number;
  lastValidatedAt: string | null;
  lastLat: number | null;
  lastLng: number | null;
  lastSpeed: number | null;
  lastAccuracy: number | null;
  lastDeviationM: number | null;
  lastRiskLevel: string | null;
  lastRiskScore: number | null;
  lastUploadError: string | null;
  validatedPoints: number;
  discardedPoints: number;
  lastTelemetry: TelemetryResponse | null;
}

interface CoordinateLike {
  lat: number;
  lng: number;
}

interface LocationTaskData {
  locations?: Location.LocationObject[];
}

export function createDefaultTrackingSnapshot(): TrackingSnapshot {
  return {
    active: false,
    tripId: null,
    mode: 'on_route',
    intervalMs: ON_ROUTE_INTERVAL_MS,
    lastValidatedAt: null,
    lastLat: null,
    lastLng: null,
    lastSpeed: null,
    lastAccuracy: null,
    lastDeviationM: null,
    lastRiskLevel: null,
    lastRiskScore: null,
    lastUploadError: null,
    validatedPoints: 0,
    discardedPoints: 0,
    lastTelemetry: null,
  };
}

export function intervalForMode(mode: TrackingMode): number {
  return mode === 'high_precision' ? HIGH_PRECISION_INTERVAL_MS : ON_ROUTE_INTERVAL_MS;
}

export function getModeLabel(mode: TrackingMode): string {
  return mode === 'high_precision'
    ? 'Off-Route: 5s high-precision'
    : 'On-Route: 20s interval';
}

export function haversineMeters(a: CoordinateLike, b: CoordinateLike): number {
  const toRadians = (value: number) => (value * Math.PI) / 180;
  const lat1 = toRadians(a.lat);
  const lat2 = toRadians(b.lat);
  const deltaLat = toRadians(b.lat - a.lat);
  const deltaLng = toRadians(b.lng - a.lng);
  const h =
    Math.sin(deltaLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(deltaLng / 2) ** 2;
  return 2 * EARTH_RADIUS_METERS * Math.asin(Math.sqrt(h));
}

/**
 * Adaptive GPS drift filter:
 * - reject readings with accuracy worse than 25m (or missing accuracy)
 * - reject stationary jitter when reported speed is below 0.5 m/s
 * - reject stationary drift smaller than 5m from the last accepted point
 */
export function validateLocationSample(
  location: Location.LocationObject,
  previous: CoordinateLike | null,
): ValidatedLocation | null {
  const accuracy = location.coords.accuracy;
  const lat = location.coords.latitude;
  const lng = location.coords.longitude;

  if (
    accuracy === null ||
    !Number.isFinite(accuracy) ||
    accuracy <= 0 ||
    accuracy > MAX_ACCURACY_METERS
  ) {
    return null;
  }
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) {
    return null;
  }

  const rawSpeed = location.coords.speed;
  const hasReportedSpeed =
    rawSpeed !== null && rawSpeed !== undefined && Number.isFinite(rawSpeed) && rawSpeed >= 0;
  if (hasReportedSpeed && rawSpeed < MIN_STATIONARY_SPEED_MPS) {
    return null;
  }

  if (previous) {
    const driftedMeters = haversineMeters(previous, { lat, lng });
    if (driftedMeters < MIN_MOVEMENT_METERS) {
      return null;
    }
  }

  const speed = hasReportedSpeed ? rawSpeed : 0;

  return {
    lat,
    lng,
    speed,
    accuracy,
    timestamp: new Date(location.timestamp).toISOString(),
  };
}

export function classifyTrackingMode(telemetry: TelemetryResponse): TrackingMode {
  const offRoute = (telemetry.deviation_m ?? 0) > OFF_ROUTE_THRESHOLD_METERS;
  const elevatedRisk =
    telemetry.persistent_deviation === true ||
    (telemetry.risk_score ?? 0) >= ELEVATED_RISK_SCORE ||
    telemetry.risk_level === 'medium' ||
    telemetry.risk_level === 'high';

  return offRoute || elevatedRisk ? 'high_precision' : 'on_route';
}

export async function getTrackingSnapshot(): Promise<TrackingSnapshot> {
  try {
    const raw = await AsyncStorage.getItem(TRACKING_SNAPSHOT_KEY);
    if (!raw) {
      return createDefaultTrackingSnapshot();
    }
    const parsed = JSON.parse(raw) as Partial<TrackingSnapshot>;
    return { ...createDefaultTrackingSnapshot(), ...parsed };
  } catch {
    return createDefaultTrackingSnapshot();
  }
}

async function writeTrackingSnapshot(snapshot: TrackingSnapshot): Promise<void> {
  await AsyncStorage.setItem(TRACKING_SNAPSHOT_KEY, JSON.stringify(snapshot));
}

async function readLastAcceptedPoint(): Promise<CoordinateLike | null> {
  try {
    const raw = await AsyncStorage.getItem(LAST_ACCEPTED_POINT_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<CoordinateLike>;
    if (typeof parsed.lat !== 'number' || typeof parsed.lng !== 'number') {
      return null;
    }
    return { lat: parsed.lat, lng: parsed.lng };
  } catch {
    return null;
  }
}

function buildTaskOptions(intervalMs: number): Location.LocationTaskOptions {
  return {
    accuracy: Location.Accuracy.High,
    timeInterval: intervalMs,
    distanceInterval: 0,
    deferredUpdatesInterval: intervalMs,
    deferredUpdatesTimeout: Math.max(intervalMs * 3, 60_000),
    pausesUpdatesAutomatically: false,
    showsBackgroundLocationIndicator: true,
    activityType: Location.ActivityType.Other,
    foregroundService: {
      notificationTitle: FOREGROUND_NOTIFICATION_TITLE,
      notificationBody: FOREGROUND_NOTIFICATION_BODY,
      notificationColor: '#14B8A6',
      killServiceOnDestroy: false,
    },
  };
}

let activeIntervalMs: number | null = null;
let updateQueue: Promise<void> = Promise.resolve();

function applyLocationUpdates(intervalMs: number): Promise<void> {
  const run = async () => {
    if (activeIntervalMs === intervalMs) {
      return;
    }
    const alreadyStarted = await Location.hasStartedLocationUpdatesAsync(
      BACKGROUND_LOCATION_TASK,
    ).catch(() => false);
    if (alreadyStarted) {
      await Location.stopLocationUpdatesAsync(BACKGROUND_LOCATION_TASK);
    }
    await Location.startLocationUpdatesAsync(
      BACKGROUND_LOCATION_TASK,
      buildTaskOptions(intervalMs),
    );
    activeIntervalMs = intervalMs;
  };

  const next = updateQueue.then(run, run);
  updateQueue = next.catch(() => undefined);
  return next;
}

async function stopLocationUpdatesIfStarted(): Promise<void> {
  try {
    const alreadyStarted = await Location.hasStartedLocationUpdatesAsync(
      BACKGROUND_LOCATION_TASK,
    ).catch(() => false);
    if (alreadyStarted) {
      await Location.stopLocationUpdatesAsync(BACKGROUND_LOCATION_TASK);
    }
  } finally {
    activeIntervalMs = null;
  }
}

async function sendTelemetry(
  tripId: string,
  point: ValidatedLocation,
): Promise<TelemetryResponse> {
  const response = await fetch(`${API_BASE_URL}/api/telemetry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      trip_id: tripId,
      lat: point.lat,
      lng: point.lng,
      // Validated sample shape
      speed: point.speed,
      accuracy: point.accuracy,
      timestamp: point.timestamp,
      // FastAPI GPSPoint field mappings
      speed_mps: point.speed,
      accuracy_m: point.accuracy,
      recorded_at: point.timestamp,
    }),
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(
      `Telemetry API ${response.status}${detail ? `: ${detail.slice(0, 120)}` : ''}`,
    );
  }
  return (await response.json()) as TelemetryResponse;
}

async function recordTaskError(message: string): Promise<void> {
  try {
    const snapshot = await getTrackingSnapshot();
    await writeTrackingSnapshot({ ...snapshot, lastUploadError: message });
  } catch {
    // AsyncStorage failure while recording an error should not crash the background task.
  }
}

async function handleBackgroundLocation(location: Location.LocationObject): Promise<void> {
  const consent = await getLocationConsent();
  if (!isBackgroundLocationAllowed(consent)) {
    return;
  }
  const tripId = await AsyncStorage.getItem(ACTIVE_TRIP_STORAGE_KEY);
  if (!tripId) {
    return;
  }

  const snapshot = await getTrackingSnapshot();

  // Effective adaptive polling gate. Native update interval is also switched, but this
  // guarantees 20s battery-saver / 5s high-precision cadence even if a native restart
  // has to wait until the app returns to the foreground.
  const sampleTimestampMs = location.timestamp;
  if (snapshot.lastValidatedAt) {
    const elapsedMs = sampleTimestampMs - Date.parse(snapshot.lastValidatedAt);
    if (
      Number.isFinite(elapsedMs) &&
      elapsedMs >= 0 &&
      elapsedMs < intervalForMode(snapshot.mode)
    ) {
      return;
    }
  }

  const previousPoint = await readLastAcceptedPoint();
  const validated = validateLocationSample(location, previousPoint);
  if (!validated) {
    await writeTrackingSnapshot({
      ...snapshot,
      active: true,
      tripId,
      discardedPoints: snapshot.discardedPoints + 1,
    });
    return;
  }

  await AsyncStorage.setItem(
    LAST_ACCEPTED_POINT_KEY,
    JSON.stringify({ lat: validated.lat, lng: validated.lng }),
  );

  let telemetry: TelemetryResponse | null = null;
  let uploadError: string | null = null;
  let nextMode = snapshot.mode;

  try {
    telemetry = await sendTelemetry(tripId, validated);
    nextMode = classifyTrackingMode(telemetry);
  } catch (error) {
    uploadError =
      error instanceof Error ? error.message : 'Telemetry upload failed';
  }

  const nextIntervalMs = intervalForMode(nextMode);
  const nextSnapshot: TrackingSnapshot = {
    ...snapshot,
    active: true,
    tripId,
    mode: nextMode,
    intervalMs: nextIntervalMs,
    lastValidatedAt: validated.timestamp,
    lastLat: validated.lat,
    lastLng: validated.lng,
    lastSpeed: validated.speed,
    lastAccuracy: validated.accuracy,
    lastDeviationM: telemetry?.deviation_m ?? snapshot.lastDeviationM,
    lastRiskLevel: telemetry?.risk_level ?? snapshot.lastRiskLevel,
    lastRiskScore: telemetry?.risk_score ?? snapshot.lastRiskScore,
    lastUploadError: uploadError,
    validatedPoints: snapshot.validatedPoints + 1,
    lastTelemetry: telemetry ?? snapshot.lastTelemetry,
  };
  await writeTrackingSnapshot(nextSnapshot);

  if (uploadError) {
    try {
      // If the backend upload failed while the active trip already has a
      // Level-2/Level-3 risk state, activate the persistent offline SIM SMS queue.
      await handleTelemetryUploadFailure({
        tripId,
        lat: validated.lat,
        lng: validated.lng,
        riskLevel: nextSnapshot.lastRiskLevel,
        riskScore: nextSnapshot.lastRiskScore,
        error: uploadError,
      });
    } catch {
      // Emergency fallback must never interrupt background location tracking.
    }
  }

  if (nextIntervalMs !== snapshot.intervalMs) {
    try {
      // Switch the native polling interval between 20s (on-route) and 5s
      // (off-route / elevated-risk). If Android blocks a restart from the
      // background, syncAdaptivePolling() retries when the app is foregrounded.
      await applyLocationUpdates(nextIntervalMs);
    } catch {
      // The adaptive gate above keeps the effective cadence correct meanwhile.
    }
  }
}

export async function startTripTracking(tripId: string): Promise<TrackingSnapshot> {
  const consent = await getLocationConsent();
  if (!isBackgroundLocationAllowed(consent)) {
    throw new Error(
      'Explicitly accept the location disclosure before starting background trip monitoring.',
    );
  }

  const [foreground, background] = await Promise.all([
    Location.getForegroundPermissionsAsync(),
    Location.getBackgroundPermissionsAsync(),
  ]);

  if (foreground.status !== 'granted' || background.status !== 'granted') {
    throw new Error(
      'Foreground and background location permissions are required to start trip monitoring.',
    );
  }

  activeIntervalMs = null;
  await AsyncStorage.setItem(ACTIVE_TRIP_STORAGE_KEY, tripId);
  await AsyncStorage.removeItem(LAST_ACCEPTED_POINT_KEY);

  try {
    await applyLocationUpdates(ON_ROUTE_INTERVAL_MS);
  } catch (error) {
    await AsyncStorage.removeItem(ACTIVE_TRIP_STORAGE_KEY);
    activeIntervalMs = null;
    throw error;
  }

  const snapshot: TrackingSnapshot = {
    ...createDefaultTrackingSnapshot(),
    active: true,
    tripId,
    mode: 'on_route',
    intervalMs: ON_ROUTE_INTERVAL_MS,
  };
  await writeTrackingSnapshot(snapshot);
  return snapshot;
}

export async function stopTripTracking(): Promise<TrackingSnapshot> {
  try {
    await stopLocationUpdatesIfStarted();
  } finally {
    activeIntervalMs = null;
    await AsyncStorage.multiRemove([ACTIVE_TRIP_STORAGE_KEY, LAST_ACCEPTED_POINT_KEY]);
  }

  const previous = await getTrackingSnapshot();
  const snapshot: TrackingSnapshot = {
    ...previous,
    active: false,
    tripId: null,
    mode: 'on_route',
    intervalMs: ON_ROUTE_INTERVAL_MS,
    lastUploadError: null,
  };
  await writeTrackingSnapshot(snapshot);
  return snapshot;
}

export async function syncAdaptivePolling(): Promise<void> {
  const snapshot = await getTrackingSnapshot();
  if (!snapshot.active) {
    return;
  }
  try {
    await applyLocationUpdates(intervalForMode(snapshot.mode));
  } catch {
    // Foreground retry is best-effort; the background task also gates cadence.
  }
}

if (!TaskManager.isTaskDefined(BACKGROUND_LOCATION_TASK)) {
  TaskManager.defineTask<LocationTaskData>(
    BACKGROUND_LOCATION_TASK,
    async ({ data, error }) => {
      if (error) {
        await recordTaskError(`Background location error: ${error.message}`);
        return;
      }

      const locations = data?.locations ?? [];
      for (const location of locations) {
        try {
          await handleBackgroundLocation(location);
        } catch (taskError) {
          await recordTaskError(
            taskError instanceof Error
              ? taskError.message
              : 'Unexpected background location task error',
          );
        }
      }
    },
  );
}
