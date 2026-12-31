import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Network from 'expo-network';
import * as SMS from 'expo-sms';
import { API_BASE_URL } from '../config/api';

export const FALLBACK_QUEUE_STORAGE_KEY = '@wayora/mobile/offline-sms-queue-v1';
export const FALLBACK_EVENTS_STORAGE_KEY = '@wayora/mobile/offline-sms-events-v1';
export const TRUSTED_CONTACTS_STORAGE_KEY = '@wayora/mobile/trusted-emergency-contacts-v1';
export const VEHICLE_REGISTRATION_STORAGE_KEY = '@wayora/mobile/vehicle-registration-v1';

export const FALLBACK_DEDUPE_WINDOW_MS = 120_000;
export const FALLBACK_SYNC_TIMEOUT_MS = 6_000;
const MAX_EVENT_LOG = 30;

export type EmergencyRiskLevel = 'medium' | 'high';
export type OfflineFallbackTrigger = 'offline' | 'upload_failed' | 'simulated_offline_test';
export type OfflineSmsStatus =
  | 'queued'
  | 'sms_handled'
  | 'sms_cancelled'
  | 'sms_unavailable'
  | 'no_contacts'
  | 'sms_failed';

export interface NetworkSnapshot {
  isConnected: boolean | null;
  isInternetReachable: boolean | null;
  type: string | null;
  updatedAt: string;
}

export interface OfflineFallbackEvent {
  event_id: string;
  trip_id: string;
  risk_level: EmergencyRiskLevel;
  risk_score: number | null;
  trigger: OfflineFallbackTrigger;
  lat: number;
  lng: number;
  maps_url: string;
  vehicle_registration: string | null;
  message: string;
  contacts: string[];
  sms_status: OfflineSmsStatus;
  sms_result: string | null;
  created_at: string;
  synced: boolean;
  synced_at: string | null;
  sync_attempts: number;
  simulated: boolean;
}

export interface OfflineFallbackSummary {
  pendingCount: number;
  totalEvents: number;
  lastEvent: OfflineFallbackEvent | null;
}

export interface TrackingFallbackContext {
  active: boolean;
  tripId: string | null;
  lat: number | null;
  lng: number | null;
  riskLevel: string | null;
  riskScore: number | null;
  lastValidatedAt?: string | null;
}

export interface OfflineSmsFallbackInput {
  tripId: string;
  lat: number;
  lng: number;
  riskLevel?: string | null;
  riskScore?: number | null;
  trigger: OfflineFallbackTrigger;
  vehicleRegistration?: string | null;
  contacts?: string[];
  simulated?: boolean;
  force?: boolean;
}

export interface EmergencySettings {
  vehicleRegistration: string;
  contacts: string[];
}

export interface FallbackSyncResult {
  attempted: number;
  synced: number;
  remaining: number;
}

export interface FallbackSmsPayloadInput {
  tripId: string;
  lat: number;
  lng: number;
  riskLevel: EmergencyRiskLevel;
  vehicleRegistration?: string | null;
}

let latestNetworkState: NetworkSnapshot = {
  isConnected: null,
  isInternetReachable: null,
  type: null,
  updatedAt: new Date().toISOString(),
};
const networkListeners = new Set<(snapshot: NetworkSnapshot) => void>();
let networkSubscription: { remove: () => void } | null = null;
let trackingContextProvider: (() => Promise<TrackingFallbackContext>) | null = null;
let storageChain: Promise<void> = Promise.resolve();
let syncPromise: Promise<FallbackSyncResult> | null = null;

function withStorageLock<T>(operation: () => Promise<T>): Promise<T> {
  const run = storageChain.then(operation, operation);
  storageChain = run.then(
    () => undefined,
    () => undefined,
  );
  return run;
}

async function readJson<T>(key: string, fallback: T): Promise<T> {
  try {
    const raw = await AsyncStorage.getItem(key);
    if (!raw) {
      return fallback;
    }
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

async function writeJson(key: string, value: unknown): Promise<void> {
  try {
    await AsyncStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Persistence failures must never crash the emergency path.
  }
}

function isOfflineFallbackEvent(value: unknown): value is OfflineFallbackEvent {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const candidate = value as Partial<OfflineFallbackEvent>;
  return (
    typeof candidate.event_id === 'string' &&
    typeof candidate.trip_id === 'string' &&
    (candidate.risk_level === 'medium' || candidate.risk_level === 'high') &&
    typeof candidate.message === 'string'
  );
}

async function readQueueUnsafe(): Promise<OfflineFallbackEvent[]> {
  const raw = await readJson<unknown>(FALLBACK_QUEUE_STORAGE_KEY, []);
  return Array.isArray(raw) ? raw.filter(isOfflineFallbackEvent) : [];
}

async function readEventsUnsafe(): Promise<OfflineFallbackEvent[]> {
  const raw = await readJson<unknown>(FALLBACK_EVENTS_STORAGE_KEY, []);
  return Array.isArray(raw) ? raw.filter(isOfflineFallbackEvent) : [];
}

export async function getFallbackQueue(): Promise<OfflineFallbackEvent[]> {
  return readQueueUnsafe();
}

export async function getFallbackEvents(): Promise<OfflineFallbackEvent[]> {
  return readEventsUnsafe();
}

export async function getOfflineFallbackSummary(): Promise<OfflineFallbackSummary> {
  const [queue, events] = await Promise.all([readQueueUnsafe(), readEventsUnsafe()]);
  return {
    pendingCount: queue.length,
    totalEvents: events.length,
    lastEvent: events[0] ?? null,
  };
}

export function resolveEmergencyRiskLevel(
  riskLevel?: string | null,
  riskScore?: number | null,
): EmergencyRiskLevel | null {
  const normalized = typeof riskLevel === 'string' ? riskLevel.trim().toLowerCase() : '';
  if (normalized === 'high' || normalized === 'medium') {
    return normalized;
  }
  if (normalized === 'low') {
    return null;
  }
  if (typeof riskScore === 'number' && Number.isFinite(riskScore)) {
    if (riskScore >= 65) {
      return 'high';
    }
    if (riskScore >= 35) {
      return 'medium';
    }
  }
  return null;
}

export function riskLevelToEmergencyLevel(level: EmergencyRiskLevel): 2 | 3 {
  return level === 'high' ? 3 : 2;
}

export function buildGoogleMapsPinUrl(lat: number, lng: number): string {
  return `https://maps.google.com/?q=${lat.toFixed(6)},${lng.toFixed(6)}`;
}

export function formatEmergencySms(input: FallbackSmsPayloadInput): string {
  const level = riskLevelToEmergencyLevel(input.riskLevel);
  const levelLabel = level === 3 ? 'L3 HIGH' : 'L2 MEDIUM';
  const coordinates = `${input.lat.toFixed(6)}, ${input.lng.toFixed(6)}`;
  const mapUrl = buildGoogleMapsPinUrl(input.lat, input.lng);
  const parts = [
    `Wayora SOS ${levelLabel}`,
    `Trip: ${input.tripId}`,
    `GPS: ${coordinates}`,
    `Map: ${mapUrl}`,
  ];
  const vehicle = (input.vehicleRegistration ?? '').trim();
  if (vehicle) {
    parts.push(`Vehicle: ${vehicle.toUpperCase()}`);
  }
  return parts.join(' | ');
}

export function normalizeContacts(contacts: string[]): string[] {
  const seen = new Set<string>();
  const normalized: string[] = [];
  for (const contact of contacts) {
    const trimmed = contact.trim();
    if (!trimmed || seen.has(trimmed)) {
      continue;
    }
    seen.add(trimmed);
    normalized.push(trimmed);
  }
  return normalized;
}

export function parseTrustedContacts(raw: string): string[] {
  return normalizeContacts(raw.split(/[,;\n]+/));
}

export async function getTrustedContacts(): Promise<string[]> {
  const raw = await readJson<unknown>(TRUSTED_CONTACTS_STORAGE_KEY, []);
  if (!Array.isArray(raw)) {
    return [];
  }
  return normalizeContacts(raw.filter((item): item is string => typeof item === 'string'));
}

export async function getVehicleRegistration(): Promise<string> {
  const raw = await readJson<unknown>(VEHICLE_REGISTRATION_STORAGE_KEY, '');
  return typeof raw === 'string' ? raw.trim() : '';
}

export async function getEmergencySettings(): Promise<EmergencySettings> {
  const [vehicleRegistration, contacts] = await Promise.all([
    getVehicleRegistration(),
    getTrustedContacts(),
  ]);
  return { vehicleRegistration, contacts };
}

export async function saveEmergencySettings(input: {
  vehicleRegistration?: string | null;
  contacts?: string[];
}): Promise<EmergencySettings> {
  const vehicleRegistration = (input.vehicleRegistration ?? '').trim();
  const contacts = normalizeContacts(input.contacts ?? []);
  try {
    await AsyncStorage.multiSet([
      [VEHICLE_REGISTRATION_STORAGE_KEY, vehicleRegistration],
      [TRUSTED_CONTACTS_STORAGE_KEY, JSON.stringify(contacts)],
    ]);
  } catch {
    // Ignore persistence errors; in-memory settings still work for this session.
  }
  return { vehicleRegistration, contacts };
}

async function enqueueEventWithDedupe(
  event: OfflineFallbackEvent,
  allowDedupe: boolean,
): Promise<{ event: OfflineFallbackEvent; created: boolean }> {
  return withStorageLock(async () => {
    const queue = await readQueueUnsafe();
    if (allowDedupe) {
      const now = Date.now();
      const duplicate = queue.find(
        (item) =>
          item.trip_id === event.trip_id &&
          item.risk_level === event.risk_level &&
          item.trigger === event.trigger &&
          now - Date.parse(item.created_at) < FALLBACK_DEDUPE_WINDOW_MS,
      );
      if (duplicate) {
        return { event: duplicate, created: false };
      }
    }

    const nextQueue = [event, ...queue.filter((item) => item.event_id !== event.event_id)];
    await writeJson(FALLBACK_QUEUE_STORAGE_KEY, nextQueue);
    const events = await readEventsUnsafe();
    const nextEvents = [
      event,
      ...events.filter((item) => item.event_id !== event.event_id),
    ].slice(0, MAX_EVENT_LOG);
    await writeJson(FALLBACK_EVENTS_STORAGE_KEY, nextEvents);
    return { event, created: true };
  });
}

async function updateEvent(event: OfflineFallbackEvent): Promise<OfflineFallbackEvent> {
  await withStorageLock(async () => {
    const queue = await readQueueUnsafe();
    const nextQueue = queue.map((item) => (item.event_id === event.event_id ? event : item));
    await writeJson(FALLBACK_QUEUE_STORAGE_KEY, nextQueue);
    const events = await readEventsUnsafe();
    const exists = events.some((item) => item.event_id === event.event_id);
    const nextEvents = (
      exists
        ? events.map((item) => (item.event_id === event.event_id ? event : item))
        : [event, ...events]
    ).slice(0, MAX_EVENT_LOG);
    await writeJson(FALLBACK_EVENTS_STORAGE_KEY, nextEvents);
  });
  return event;
}

async function markEventSynced(eventId: string): Promise<void> {
  await withStorageLock(async () => {
    const queue = await readQueueUnsafe();
    const target = queue.find((item) => item.event_id === eventId);
    const nextQueue = queue.filter((item) => item.event_id !== eventId);
    await writeJson(FALLBACK_QUEUE_STORAGE_KEY, nextQueue);

    const events = await readEventsUnsafe();
    const syncedAt = new Date().toISOString();
    const exists = events.some((item) => item.event_id === eventId);
    let nextEvents = events.map((item) =>
      item.event_id === eventId ? { ...item, synced: true, synced_at: syncedAt } : item,
    );
    if (!exists && target) {
      nextEvents = [{ ...target, synced: true, synced_at: syncedAt }, ...nextEvents];
    }
    await writeJson(FALLBACK_EVENTS_STORAGE_KEY, nextEvents.slice(0, MAX_EVENT_LOG));
  });
}

async function bumpSyncAttempt(eventId: string): Promise<void> {
  await withStorageLock(async () => {
    const queue = await readQueueUnsafe();
    const nextQueue = queue.map((item) =>
      item.event_id === eventId ? { ...item, sync_attempts: item.sync_attempts + 1 } : item,
    );
    await writeJson(FALLBACK_QUEUE_STORAGE_KEY, nextQueue);
    const events = await readEventsUnsafe();
    const nextEvents = events.map((item) =>
      item.event_id === eventId ? { ...item, sync_attempts: item.sync_attempts + 1 } : item,
    );
    await writeJson(FALLBACK_EVENTS_STORAGE_KEY, nextEvents.slice(0, MAX_EVENT_LOG));
  });
}

async function attemptEmergencySms(event: OfflineFallbackEvent): Promise<OfflineFallbackEvent> {
  const next: OfflineFallbackEvent = { ...event };

  if (event.contacts.length === 0) {
    next.sms_status = 'no_contacts';
    next.sms_result =
      'No trusted emergency contacts configured; fallback SMS payload is queued locally.';
    return updateEvent(next);
  }

  let smsAvailable = false;
  try {
    smsAvailable = await SMS.isAvailableAsync();
  } catch {
    smsAvailable = false;
  }

  if (!smsAvailable) {
    next.sms_status = 'sms_unavailable';
    next.sms_result =
      'SMS is unavailable on this device/emulator; fallback payload kept in the persistent queue.';
    return updateEvent(next);
  }

  try {
    const result = await SMS.sendSMSAsync(event.contacts, event.message);
    if (result.result === 'cancelled') {
      next.sms_status = 'sms_cancelled';
      next.sms_result =
        'SMS composer was cancelled before sending; fallback event remains queued.';
    } else {
      next.sms_status = 'sms_handled';
      next.sms_result = `SMS composer handed to the device messaging app (result: ${result.result}); delivery is not verified by the app.`;
    }
  } catch (error) {
    next.sms_status = 'sms_failed';
    next.sms_result =
      error instanceof Error
        ? error.message
        : 'SMS send failed; fallback event remains queued.';
  }
  return updateEvent(next);
}

export async function queueOfflineSmsFallback(
  input: OfflineSmsFallbackInput,
): Promise<OfflineFallbackEvent> {
  const tripId = input.tripId.trim();
  if (!tripId) {
    throw new Error('tripId is required for offline emergency SMS fallback.');
  }
  if (
    !Number.isFinite(input.lat) ||
    input.lat < -90 ||
    input.lat > 90 ||
    !Number.isFinite(input.lng) ||
    input.lng < -180 ||
    input.lng > 180
  ) {
    throw new Error('Valid lat/lng coordinates are required for offline emergency SMS fallback.');
  }
  const riskLevel = resolveEmergencyRiskLevel(input.riskLevel, input.riskScore);
  if (!riskLevel) {
    throw new Error('Offline SMS fallback only activates for Level-2 or Level-3 risk states.');
  }

  const [storedContacts, storedVehicle] = await Promise.all([
    getTrustedContacts(),
    getVehicleRegistration(),
  ]);
  const contacts = normalizeContacts(input.contacts ?? storedContacts);
  const vehicleRegistration = (input.vehicleRegistration ?? storedVehicle ?? '').trim() || null;
  const lat = Number(input.lat.toFixed(6));
  const lng = Number(input.lng.toFixed(6));
  const riskScore =
    typeof input.riskScore === 'number' && Number.isFinite(input.riskScore)
      ? Math.round(input.riskScore)
      : null;

  const event: OfflineFallbackEvent = {
    event_id: `fallback-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    trip_id: tripId,
    risk_level: riskLevel,
    risk_score: riskScore,
    trigger: input.trigger,
    lat,
    lng,
    maps_url: buildGoogleMapsPinUrl(lat, lng),
    vehicle_registration: vehicleRegistration,
    message: formatEmergencySms({
      tripId,
      lat,
      lng,
      riskLevel,
      vehicleRegistration,
    }),
    contacts,
    sms_status: 'queued',
    sms_result: null,
    created_at: new Date().toISOString(),
    synced: false,
    synced_at: null,
    sync_attempts: 0,
    simulated: input.simulated ?? input.trigger === 'simulated_offline_test',
  };

  const allowDedupe = input.force !== true && input.trigger !== 'simulated_offline_test';
  const { event: storedEvent, created } = await enqueueEventWithDedupe(event, allowDedupe);
  if (!created) {
    return storedEvent;
  }

  const updated = await attemptEmergencySms(storedEvent);
  if (latestNetworkState.isConnected !== false) {
    // Sync in the background; failed syncs stay in the persistent queue.
    void syncOfflineFallbackQueue();
  }
  return updated;
}

async function postFallbackEvent(event: OfflineFallbackEvent): Promise<boolean> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), FALLBACK_SYNC_TIMEOUT_MS);
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/trips/${encodeURIComponent(event.trip_id)}/fallback-events`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          event_id: event.event_id,
          trip_id: event.trip_id,
          risk_level: event.risk_level,
          risk_score: event.risk_score,
          trigger: event.trigger,
          lat: event.lat,
          lng: event.lng,
          maps_url: event.maps_url,
          vehicle_registration: event.vehicle_registration,
          message: event.message,
          contacts: event.contacts,
          sms_status: event.sms_status,
          sms_result: event.sms_result,
          created_at: event.created_at,
        }),
        signal: controller.signal,
      },
    );
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

async function runQueueSync(): Promise<FallbackSyncResult> {
  const queue = await getFallbackQueue();
  if (queue.length === 0) {
    return { attempted: 0, synced: 0, remaining: 0 };
  }
  let synced = 0;
  for (const event of queue) {
    const ok = await postFallbackEvent(event);
    if (ok) {
      synced += 1;
      await markEventSynced(event.event_id);
    } else {
      await bumpSyncAttempt(event.event_id);
    }
  }
  const remainingQueue = await getFallbackQueue();
  return { attempted: queue.length, synced, remaining: remainingQueue.length };
}

export async function syncOfflineFallbackQueue(): Promise<FallbackSyncResult> {
  if (syncPromise) {
    return syncPromise;
  }
  syncPromise = runQueueSync().finally(() => {
    syncPromise = null;
  });
  return syncPromise;
}

function normalizeNetworkState(state: Network.NetworkState): NetworkSnapshot {
  return {
    isConnected: typeof state.isConnected === 'boolean' ? state.isConnected : null,
    isInternetReachable:
      typeof state.isInternetReachable === 'boolean' ? state.isInternetReachable : null,
    type: typeof state.type === 'string' ? state.type : null,
    updatedAt: new Date().toISOString(),
  };
}

function emitNetworkState(snapshot: NetworkSnapshot): void {
  latestNetworkState = snapshot;
  for (const listener of networkListeners) {
    try {
      listener(snapshot);
    } catch {
      // Listener failures must not break connectivity monitoring.
    }
  }
}

export function getLastKnownNetworkState(): NetworkSnapshot {
  return latestNetworkState;
}

export function subscribeToNetworkState(
  listener: (snapshot: NetworkSnapshot) => void,
): () => void {
  networkListeners.add(listener);
  listener(latestNetworkState);
  return () => {
    networkListeners.delete(listener);
  };
}

async function activateFallbackForTrackedTripIfNeeded(): Promise<OfflineFallbackEvent | null> {
  if (latestNetworkState.isConnected !== false || !trackingContextProvider) {
    return null;
  }
  try {
    const context = await trackingContextProvider();
    if (
      !context.active ||
      !context.tripId ||
      typeof context.lat !== 'number' ||
      typeof context.lng !== 'number'
    ) {
      return null;
    }
    const riskLevel = resolveEmergencyRiskLevel(context.riskLevel, context.riskScore);
    if (!riskLevel) {
      return null;
    }
    return await queueOfflineSmsFallback({
      tripId: context.tripId,
      lat: context.lat,
      lng: context.lng,
      riskLevel,
      riskScore: context.riskScore,
      trigger: 'offline',
    });
  } catch {
    return null;
  }
}

async function handleNetworkTransition(snapshot: NetworkSnapshot): Promise<void> {
  if (snapshot.isConnected === false) {
    await activateFallbackForTrackedTripIfNeeded();
  } else if (snapshot.isConnected === true) {
    void syncOfflineFallbackQueue();
  }
}

export async function initializeOfflineFallbackMonitor(
  provider?: () => Promise<TrackingFallbackContext>,
): Promise<NetworkSnapshot> {
  if (provider) {
    trackingContextProvider = provider;
  }
  if (!networkSubscription) {
    try {
      networkSubscription = Network.addNetworkStateListener((state) => {
        const snapshot = normalizeNetworkState(state);
        emitNetworkState(snapshot);
        void handleNetworkTransition(snapshot);
      });
    } catch {
      networkSubscription = null;
    }
  }

  let snapshot = latestNetworkState;
  try {
    snapshot = normalizeNetworkState(await Network.getNetworkStateAsync());
    emitNetworkState(snapshot);
  } catch {
    // Keep the last known state if expo-network is unavailable.
  }
  await handleNetworkTransition(snapshot);
  return snapshot;
}

export async function handleTelemetryUploadFailure(input: {
  tripId: string;
  lat: number;
  lng: number;
  riskLevel?: string | null;
  riskScore?: number | null;
  error?: string | null;
}): Promise<OfflineFallbackEvent | null> {
  const riskLevel = resolveEmergencyRiskLevel(input.riskLevel, input.riskScore);
  if (!riskLevel) {
    return null;
  }
  return queueOfflineSmsFallback({
    tripId: input.tripId,
    lat: input.lat,
    lng: input.lng,
    riskLevel,
    riskScore: input.riskScore,
    trigger: 'upload_failed',
  });
}

export async function simulateOfflineOffRouteTest(context?: {
  tripId?: string | null;
  lat?: number | null;
  lng?: number | null;
  riskScore?: number | null;
}): Promise<OfflineFallbackEvent> {
  const tripId = context?.tripId?.trim() || `SIM-${Date.now().toString(36).toUpperCase()}`;
  const lat =
    typeof context?.lat === 'number' && Number.isFinite(context.lat) ? context.lat : 12.9352;
  const lng =
    typeof context?.lng === 'number' && Number.isFinite(context.lng) ? context.lng : 77.6245;
  const riskScore =
    typeof context?.riskScore === 'number' && Number.isFinite(context.riskScore)
      ? Math.max(65, Math.min(100, Math.round(context.riskScore)))
      : 82;

  // This forces the offline emergency path locally without toggling the PC or
  // device network connection. The real network state is left untouched.
  return queueOfflineSmsFallback({
    tripId,
    lat,
    lng,
    riskLevel: 'high',
    riskScore,
    trigger: 'simulated_offline_test',
    simulated: true,
    force: true,
  });
}
