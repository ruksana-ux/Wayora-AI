import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import { requireOptionalNativeModule } from 'expo-modules-core';
import { API_BASE_URL } from '../config/api';
import {
  SILENT_SOS_AUDIO_HOLD_MS,
  syncAudioBlackboxForRisk,
} from './audioBlackbox';
import {
  getLastKnownNetworkState,
  queueOfflineSmsFallback,
} from './offlineSmsFallback';

export const CODE_PHRASE_STORAGE_KEY = '@wayora/mobile/discreet-code-phrase-v1';
export const VOICE_GUARD_ENABLED_STORAGE_KEY = '@wayora/mobile/voice-guard-enabled-v1';
export const DEFAULT_CODE_PHRASE = 'remind me to water the plants';
export const SILENT_SOS_ACK = 'Reminder noted.';
export const SILENT_SOS_TEST_CONFIRMATION = 'Reminder saved';
export const LIVE_MATCH_COOLDOWN_MS = 12_000;

const SILENT_SOS_TIMEOUT_MS = 7_000;
const CODE_PHRASE_SYNC_TIMEOUT_MS = 8_000;
const LISTENER_RESTART_BASE_MS = 600;
const LISTENER_RESTART_MAX_MS = 5_000;
const MAX_TRANSCRIPT_BUFFER_CHARS = 480;
const MIN_CODE_PHRASE_CHARS = 6;
const MAX_CODE_PHRASE_CHARS = 160;
const MAX_CODE_PHRASE_WORDS = 16;

/**
 * `expo-speech-recognition` registers a native Expo module in dev-client and
 * native builds. Requiring it optionally keeps Expo Go and TypeScript builds
 * working even when the native package is not linked; manual phrase simulation
 * remains available in every build.
 */
const SPEECH_RECOGNITION_MODULE_NAMES = [
  'ExpoSpeechRecognition',
  'ExpoSpeechRecognitionModule',
] as const;

const SPEECH_RECOGNITION_START_OPTIONS: Record<string, unknown> = {
  lang: 'en-IN',
  interimResults: true,
  continuous: true,
  addsPunctuation: true,
  maxAlternatives: 1,
};

export type VoiceGuardStatus =
  | 'off'
  | 'starting'
  | 'listening'
  | 'unavailable'
  | 'permission_denied'
  | 'error';

export type SilentSosDispatchMode = 'backend' | 'offline_queue' | 'local_test';

export interface VoiceCodePhraseSnapshot {
  initialized: boolean;
  enabled: boolean;
  status: VoiceGuardStatus;
  nativeAvailable: boolean;
  codePhrase: string;
  isCustomPhrase: boolean;
  tripId: string | null;
  lastTriggerAt: string | null;
  lastTriggerTripId: string | null;
  lastAck: string | null;
  lastError: string | null;
}

export interface SilentSosDispatchResult {
  triggered: boolean;
  silentAck: string;
  sosLevel: number;
  source: 'live_listener' | 'simulated_test';
  tripId: string | null;
  dispatchedAt: string;
  apiReachable: boolean;
  apiConfirmed: boolean;
  offlineSmsQueued: boolean;
  audioBlackboxStarted: boolean;
  mode: SilentSosDispatchMode;
}

export interface SaveCodePhraseResult {
  phrase: string;
  synced: boolean;
  error: string | null;
}

export type VoiceCodePhraseListener = (snapshot: VoiceCodePhraseSnapshot) => void;

interface SpeechSubscription {
  remove?: () => void;
}

interface NativeSpeechRecognitionModule {
  requestPermissionsAsync?: () => Promise<{ granted?: boolean } | undefined>;
  requestPermissions?: () => Promise<{ granted?: boolean } | undefined>;
  start?: (options: Record<string, unknown>) => void;
  stop?: () => void;
  abort?: () => void;
  addListener?: (eventName: string, listener: (event: unknown) => void) => SpeechSubscription | void;
  removeAllListeners?: (eventName: string) => void;
}

interface SpeechEventPayload {
  isFinal?: boolean;
  results?: unknown;
  transcript?: unknown;
  error?: unknown;
  message?: unknown;
}

interface Coordinates {
  lat: number;
  lng: number;
}

const listeners = new Set<VoiceCodePhraseListener>();
let initPromise: Promise<VoiceCodePhraseSnapshot> | null = null;
let cachedNativeModule: NativeSpeechRecognitionModule | null | undefined;

let snapshot: VoiceCodePhraseSnapshot = {
  initialized: false,
  enabled: false,
  status: 'off',
  nativeAvailable: false,
  codePhrase: DEFAULT_CODE_PHRASE,
  isCustomPhrase: false,
  tripId: null,
  lastTriggerAt: null,
  lastTriggerTripId: null,
  lastAck: null,
  lastError: null,
};

let tripContext: { tripId: string | null; lat: number | null; lng: number | null } = {
  tripId: null,
  lat: null,
  lng: null,
};
let desiredTripId: string | null = null;
let activeListenTripId: string | null = null;
let listenerGeneration = 0;
let nativeSubscriptions: SpeechSubscription[] = [];
let restartTimer: ReturnType<typeof setTimeout> | null = null;
let restartBackoffMs = LISTENER_RESTART_BASE_MS;
let finalTranscriptBuffer = '';
let interimTranscript = '';
let lastLiveTriggerAt = 0;
let lastLiveTriggerTripId: string | null = null;

function updateSnapshot(patch: Partial<VoiceCodePhraseSnapshot>): void {
  snapshot = { ...snapshot, ...patch };
  for (const listener of listeners) {
    try {
      listener({ ...snapshot });
    } catch {
      // Listener failures must never break the silent SOS path.
    }
  }
}

export function getVoiceGuardSnapshot(): VoiceCodePhraseSnapshot {
  return { ...snapshot };
}

export function subscribeToVoiceGuard(listener: VoiceCodePhraseListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function numberOrNull(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Unexpected error';
}

function getNativeSpeechModule(): NativeSpeechRecognitionModule | null {
  if (cachedNativeModule !== undefined) {
    return cachedNativeModule;
  }
  for (const moduleName of SPEECH_RECOGNITION_MODULE_NAMES) {
    try {
      const loaded = requireOptionalNativeModule<NativeSpeechRecognitionModule>(moduleName);
      if (loaded && typeof loaded.start === 'function') {
        cachedNativeModule = loaded;
        return loaded;
      }
    } catch {
      // Try the next registered module name.
    }
  }
  cachedNativeModule = null;
  return null;
}

const VOICE_PUNCTUATION_PATTERN =
  /[!"#$%&'()*+,\-./:;<=>?@[\\\]^_`{|}~\u2018\u2019\u201c\u201d\u2013\u2014\u2026]+/g;

export function normalizeVoiceText(value: string): string {
  return (value || '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(VOICE_PUNCTUATION_PATTERN, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function normalizeCodePhrase(value: string): string {
  return normalizeVoiceText(value);
}

export function isValidCodePhrase(value: string): boolean {
  const normalized = normalizeCodePhrase(value);
  if (normalized.length < MIN_CODE_PHRASE_CHARS || normalized.length > MAX_CODE_PHRASE_CHARS) {
    return false;
  }
  const words = normalized.split(' ').filter(Boolean);
  return words.length >= 2 && words.length <= MAX_CODE_PHRASE_WORDS;
}

export function transcriptMatchesCodePhrase(
  transcript: string,
  codePhrase: string = snapshot.codePhrase,
): boolean {
  const normalizedPhrase = normalizeCodePhrase(codePhrase);
  const normalizedTranscript = normalizeCodePhrase(transcript);
  if (!normalizedPhrase || !normalizedTranscript) {
    return false;
  }
  return ` ${normalizedTranscript} `.includes(` ${normalizedPhrase} `);
}

export async function getStoredCodePhrase(): Promise<string> {
  try {
    const stored = await AsyncStorage.getItem(CODE_PHRASE_STORAGE_KEY);
    const normalized = normalizeCodePhrase(stored ?? '');
    if (isValidCodePhrase(normalized)) {
      return normalized;
    }
  } catch {
    // Fall back to the documented default phrase.
  }
  return DEFAULT_CODE_PHRASE;
}

export async function initializeVoiceCodePhrase(): Promise<VoiceCodePhraseSnapshot> {
  if (initPromise) {
    return initPromise;
  }
  initPromise = (async () => {
    try {
      const [storedPhrase, storedEnabled] = await Promise.all([
        AsyncStorage.getItem(CODE_PHRASE_STORAGE_KEY),
        AsyncStorage.getItem(VOICE_GUARD_ENABLED_STORAGE_KEY),
      ]);
      const normalizedPhrase = normalizeCodePhrase(storedPhrase ?? '');
      const codePhrase = isValidCodePhrase(normalizedPhrase)
        ? normalizedPhrase
        : DEFAULT_CODE_PHRASE;
      updateSnapshot({
        initialized: true,
        enabled: storedEnabled === 'true',
        codePhrase,
        isCustomPhrase: codePhrase !== DEFAULT_CODE_PHRASE,
        nativeAvailable: getNativeSpeechModule() !== null,
      });
    } catch {
      updateSnapshot({
        initialized: true,
        nativeAvailable: getNativeSpeechModule() !== null,
      });
    }
    return { ...snapshot };
  })();
  return initPromise;
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

export async function saveCodePhrase(
  input: string,
  apiBaseUrl: string = API_BASE_URL,
): Promise<SaveCodePhraseResult> {
  if (!snapshot.initialized) {
    await initializeVoiceCodePhrase();
  }
  const normalized = normalizeCodePhrase(input);
  if (normalized.length < MIN_CODE_PHRASE_CHARS) {
    throw new Error('Enter a discreet phrase with at least 6 characters.');
  }
  const words = normalized.split(' ').filter(Boolean);
  if (words.length < 2) {
    throw new Error('Enter a discreet phrase with at least two words.');
  }
  if (normalized.length > MAX_CODE_PHRASE_CHARS || words.length > MAX_CODE_PHRASE_WORDS) {
    throw new Error('Keep the discreet phrase under 16 words.');
  }

  await AsyncStorage.setItem(CODE_PHRASE_STORAGE_KEY, normalized).catch(() => undefined);
  updateSnapshot({
    initialized: true,
    codePhrase: normalized,
    isCustomPhrase: normalized !== DEFAULT_CODE_PHRASE,
  });

  const baseUrl = apiBaseUrl.replace(/\/+$/, '');
  try {
    const response = await fetchWithTimeout(
      `${baseUrl}/api/users/me/code-phrase`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code_phrase: normalized }),
      },
      CODE_PHRASE_SYNC_TIMEOUT_MS,
    );
    if (!response.ok) {
      const detail = await response.text().catch(() => '');
      return {
        phrase: normalized,
        synced: false,
        error: detail ? detail.slice(0, 180) : `Server returned ${response.status}`,
      };
    }
    return { phrase: normalized, synced: true, error: null };
  } catch (error) {
    return { phrase: normalized, synced: false, error: errorMessage(error) };
  }
}

export function formatVoiceGuardLabel(state: VoiceCodePhraseSnapshot = snapshot): string {
  if (!state.enabled) {
    return 'Voice Guard: Off';
  }
  if (!state.tripId) {
    return 'Voice Guard: Ready';
  }
  switch (state.status) {
    case 'listening':
      return 'Voice Guard: Listening';
    case 'starting':
      return 'Voice Guard: Starting';
    case 'unavailable':
      return 'Voice Guard: Test mode';
    case 'permission_denied':
      return 'Voice Guard: Permission needed';
    case 'error':
      return 'Voice Guard: Retry needed';
    default:
      return 'Voice Guard: Standby';
  }
}

export function formatVoiceGuardDetail(
  state: VoiceCodePhraseSnapshot = snapshot,
  hasActiveTrip: boolean = Boolean(state.tripId),
): string {
  if (!state.enabled) {
    return 'Off — hands-free listening is paused. Manual simulation still works.';
  }
  if (!hasActiveTrip) {
    return 'Ready — listening starts automatically when a trip begins.';
  }
  switch (state.status) {
    case 'listening':
      return 'Listening on-device for your discreet phrase during this trip.';
    case 'starting':
      return 'Starting on-device speech recognition…';
    case 'permission_denied':
      return 'Speech/microphone permission was not granted. Manual simulation still works.';
    case 'unavailable':
      return 'Native speech module unavailable in this build (Expo Go / no dev-client module). Manual simulation still works.';
    case 'error':
      return 'Speech listener paused after an error. Toggle listening off and on to retry.';
    default:
      return 'Standby.';
  }
}

async function requestSpeechPermission(
  native: NativeSpeechRecognitionModule,
): Promise<{ granted?: boolean } | undefined> {
  try {
    if (typeof native.requestPermissionsAsync === 'function') {
      return await native.requestPermissionsAsync();
    }
    if (typeof native.requestPermissions === 'function') {
      return await native.requestPermissions();
    }
  } catch {
    return undefined;
  }
  return undefined;
}

function extractTranscript(payload: SpeechEventPayload): string {
  const { results } = payload;
  if (Array.isArray(results)) {
    for (const item of results) {
      if (
        item &&
        typeof item === 'object' &&
        typeof (item as { transcript?: unknown }).transcript === 'string'
      ) {
        const text = (item as { transcript: string }).transcript.trim();
        if (text) {
          return text;
        }
      }
    }
  }
  if (typeof payload.transcript === 'string' && payload.transcript.trim()) {
    return payload.transcript.trim();
  }
  return '';
}

function appendTranscriptEvent(payload: SpeechEventPayload, transcript: string): string {
  if (payload.isFinal === true) {
    const normalizedExisting = normalizeVoiceText(finalTranscriptBuffer);
    const normalizedIncoming = normalizeVoiceText(transcript);
    if (
      normalizedIncoming &&
      !` ${normalizedExisting} `.includes(` ${normalizedIncoming} `)
    ) {
      finalTranscriptBuffer = `${finalTranscriptBuffer} ${transcript}`
        .replace(/\s+/g, ' ')
        .trim()
        .slice(-MAX_TRANSCRIPT_BUFFER_CHARS);
    }
    interimTranscript = '';
  } else {
    interimTranscript = transcript;
  }
  const combined = `${finalTranscriptBuffer} ${interimTranscript}`.trim();
  return combined.slice(-MAX_TRANSCRIPT_BUFFER_CHARS);
}

function resetTranscriptBuffer(): void {
  finalTranscriptBuffer = '';
  interimTranscript = '';
}

async function teardownNativeSpeech(): Promise<void> {
  if (restartTimer) {
    clearTimeout(restartTimer);
    restartTimer = null;
  }
  const subscriptions = nativeSubscriptions;
  nativeSubscriptions = [];
  for (const subscription of subscriptions) {
    try {
      subscription.remove?.();
    } catch {
      // Ignore listener cleanup failures.
    }
  }
  const native = getNativeSpeechModule();
  if (native) {
    for (const eventName of ['result', 'partialresult', 'error', 'end', 'start']) {
      try {
        native.removeAllListeners?.(eventName);
      } catch {
        // Ignore event cleanup failures.
      }
    }
    try {
      native.abort?.();
    } catch {
      try {
        native.stop?.();
      } catch {
        // Ignore stop failures during teardown.
      }
    }
  }
  resetTranscriptBuffer();
}

function scheduleNativeRestart(
  native: NativeSpeechRecognitionModule,
  tripId: string,
  generation: number,
): void {
  if (restartTimer) {
    clearTimeout(restartTimer);
  }
  const delay = restartBackoffMs;
  restartBackoffMs = Math.min(LISTENER_RESTART_MAX_MS, Math.round(restartBackoffMs * 1.5));
  restartTimer = setTimeout(() => {
    restartTimer = null;
    if (
      generation !== listenerGeneration ||
      !snapshot.enabled ||
      desiredTripId !== tripId ||
      activeListenTripId !== tripId
    ) {
      return;
    }
    try {
      native.start?.(SPEECH_RECOGNITION_START_OPTIONS);
    } catch (error) {
      if (generation === listenerGeneration) {
        updateSnapshot({ status: 'error', lastError: errorMessage(error) });
      }
    }
  }, delay);
}

function attachNativeListeners(
  native: NativeSpeechRecognitionModule,
  tripId: string,
  generation: number,
): void {
  if (typeof native.addListener !== 'function') {
    return;
  }

  const handleResult = (event: unknown) => {
    if (generation !== listenerGeneration) {
      return;
    }
    const payload = (event ?? {}) as SpeechEventPayload;
    const transcript = extractTranscript(payload);
    if (!transcript) {
      return;
    }
    restartBackoffMs = LISTENER_RESTART_BASE_MS;
    const combinedTranscript = appendTranscriptEvent(payload, transcript);
    void handleLiveTranscript(combinedTranscript, tripId);
  };

  const handleError = (event: unknown) => {
    if (generation !== listenerGeneration) {
      return;
    }
    const payload = (event ?? {}) as SpeechEventPayload;
    const code = typeof payload.error === 'string' ? payload.error.toLowerCase() : '';
    const message =
      typeof payload.message === 'string' && payload.message.trim()
        ? payload.message.trim()
        : code || 'Speech recognition error';
    if (code.includes('not-allowed') || code.includes('permission')) {
      updateSnapshot({ status: 'permission_denied', lastError: message });
      return;
    }
    if (
      code === 'no-speech' ||
      code === 'no-match' ||
      code === 'speech-timeout'
    ) {
      return;
    }
    updateSnapshot({ lastError: message });
  };

  const handleEnd = () => {
    if (
      generation !== listenerGeneration ||
      !snapshot.enabled ||
      desiredTripId !== tripId ||
      activeListenTripId !== tripId
    ) {
      return;
    }
    scheduleNativeRestart(native, tripId, generation);
  };

  const subscriptions: Array<SpeechSubscription | void> = [
    native.addListener('result', handleResult),
    native.addListener('partialresult', handleResult),
    native.addListener('error', handleError),
    native.addListener('end', handleEnd),
  ];
  nativeSubscriptions = subscriptions.filter(
    (subscription): subscription is SpeechSubscription =>
      Boolean(subscription && typeof subscription === 'object'),
  );
}

async function startVoiceCodePhraseListener(tripId: string): Promise<void> {
  const myGeneration = listenerGeneration + 1;
  listenerGeneration = myGeneration;
  activeListenTripId = tripId;
  restartBackoffMs = LISTENER_RESTART_BASE_MS;
  resetTranscriptBuffer();
  await teardownNativeSpeech();

  const native = getNativeSpeechModule();
  if (!native || typeof native.start !== 'function') {
    updateSnapshot({
      status: 'unavailable',
      nativeAvailable: false,
      lastError: null,
    });
    return;
  }

  updateSnapshot({
    status: 'starting',
    nativeAvailable: true,
    lastError: null,
  });

  const permission = await requestSpeechPermission(native);
  if (myGeneration !== listenerGeneration) {
    return;
  }
  if (permission && permission.granted === false) {
    updateSnapshot({
      status: 'permission_denied',
      lastError: 'Microphone and speech recognition permission are required.',
    });
    return;
  }

  attachNativeListeners(native, tripId, myGeneration);
  try {
    native.start(SPEECH_RECOGNITION_START_OPTIONS);
    updateSnapshot({ status: 'listening', lastError: null });
  } catch (error) {
    if (myGeneration === listenerGeneration) {
      updateSnapshot({ status: 'error', lastError: errorMessage(error) });
    }
  }
}

export async function stopVoiceCodePhraseListener(): Promise<VoiceCodePhraseSnapshot> {
  listenerGeneration += 1;
  activeListenTripId = null;
  desiredTripId = null;
  await teardownNativeSpeech();
  updateSnapshot({ status: 'off', tripId: null });
  return { ...snapshot };
}

export async function syncVoiceGuardForTrip(
  tripId: string | null,
  context?: { lat?: number | null; lng?: number | null },
): Promise<VoiceCodePhraseSnapshot> {
  if (!snapshot.initialized) {
    await initializeVoiceCodePhrase();
  }
  const nextTripId = tripId && tripId.trim() ? tripId.trim() : null;
  const sameTrip = nextTripId !== null && nextTripId === tripContext.tripId;
  tripContext = {
    tripId: nextTripId,
    lat: context ? numberOrNull(context.lat) : sameTrip ? tripContext.lat : null,
    lng: context ? numberOrNull(context.lng) : sameTrip ? tripContext.lng : null,
  };
  desiredTripId = nextTripId;

  if (!snapshot.enabled || !nextTripId) {
    if (activeListenTripId !== null || snapshot.status !== 'off') {
      await stopVoiceCodePhraseListener();
    }
    desiredTripId = nextTripId;
    if (snapshot.tripId !== nextTripId || snapshot.nativeAvailable !== (getNativeSpeechModule() !== null)) {
      updateSnapshot({
        tripId: nextTripId,
        nativeAvailable: getNativeSpeechModule() !== null,
      });
    }
    return { ...snapshot };
  }

  if (snapshot.tripId !== nextTripId) {
    updateSnapshot({ tripId: nextTripId });
  }
  if (activeListenTripId === nextTripId) {
    return { ...snapshot };
  }
  await startVoiceCodePhraseListener(nextTripId);
  return { ...snapshot };
}

export async function setVoiceGuardEnabled(enabled: boolean): Promise<VoiceCodePhraseSnapshot> {
  if (!snapshot.initialized) {
    await initializeVoiceCodePhrase();
  }
  await AsyncStorage.setItem(
    VOICE_GUARD_ENABLED_STORAGE_KEY,
    enabled ? 'true' : 'false',
  ).catch(() => undefined);
  updateSnapshot({ enabled });
  if (!enabled) {
    await stopVoiceCodePhraseListener();
    return { ...snapshot };
  }
  return syncVoiceGuardForTrip(tripContext.tripId, {
    lat: tripContext.lat,
    lng: tripContext.lng,
  });
}

function isValidCoordinates(lat: number | null | undefined, lng: number | null | undefined): boolean {
  return (
    typeof lat === 'number' &&
    Number.isFinite(lat) &&
    lat >= -90 &&
    lat <= 90 &&
    typeof lng === 'number' &&
    Number.isFinite(lng) &&
    lng >= -180 &&
    lng <= 180
  );
}

async function resolveEmergencyCoordinates(
  lat: number | null | undefined,
  lng: number | null | undefined,
): Promise<Coordinates | null> {
  if (isValidCoordinates(lat, lng)) {
    return {
      lat: Number((lat as number).toFixed(6)),
      lng: Number((lng as number).toFixed(6)),
    };
  }
  try {
    const lastKnown = await Location.getLastKnownPositionAsync({
      maxAge: 5 * 60_000,
      requiredAccuracy: 250,
    });
    if (
      lastKnown &&
      isValidCoordinates(lastKnown.coords.latitude, lastKnown.coords.longitude)
    ) {
      return {
        lat: Number(lastKnown.coords.latitude.toFixed(6)),
        lng: Number(lastKnown.coords.longitude.toFixed(6)),
      };
    }
  } catch {
    // Proceed without coordinates if no cached fix is available.
  }
  return null;
}

async function dispatchSilentSos(params: {
  transcript: string;
  tripId: string | null;
  lat?: number | null;
  lng?: number | null;
  apiBaseUrl?: string;
  source: 'live_listener' | 'simulated_test';
}): Promise<SilentSosDispatchResult> {
  const baseUrl = (params.apiBaseUrl || API_BASE_URL).replace(/\/+$/, '');
  const tripId = params.tripId && params.tripId.trim() ? params.tripId.trim() : null;
  const dispatchedAt = new Date().toISOString();

  let audioBlackboxStarted = false;
  if (tripId) {
    try {
      const audioState = await syncAudioBlackboxForRisk(tripId, 'high', {
        force: true,
        holdMs: SILENT_SOS_AUDIO_HOLD_MS,
      });
      audioBlackboxStarted = audioState.active;
    } catch {
      audioBlackboxStarted = false;
    }
  }

  const coordinates = await resolveEmergencyCoordinates(params.lat, params.lng);
  let apiReachable = false;
  let apiConfirmed = false;
  let silentAck = SILENT_SOS_ACK;
  let sosLevel = 3;

  if (tripId) {
    try {
      const response = await fetchWithTimeout(
        `${baseUrl}/api/trips/${encodeURIComponent(tripId)}/silent-sos`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            transcript: params.transcript,
            lat: coordinates?.lat ?? null,
            lng: coordinates?.lng ?? null,
            silent_mode: true,
          }),
        },
        SILENT_SOS_TIMEOUT_MS,
      );
      if (response.ok) {
        apiReachable = true;
        const payload = (await response.json().catch(() => null)) as
          | { triggered?: boolean; silent_ack?: string; sos_level?: number }
          | null;
        if (payload) {
          apiConfirmed = payload.triggered === true;
          if (typeof payload.silent_ack === 'string' && payload.silent_ack.trim()) {
            silentAck = payload.silent_ack;
          }
          if (typeof payload.sos_level === 'number' && Number.isFinite(payload.sos_level)) {
            sosLevel = payload.sos_level;
          }
        }
      }
    } catch {
      apiReachable = false;
    }
  }

  const triggered = tripId && apiReachable ? apiConfirmed : true;
  if (!triggered) {
    return {
      triggered: false,
      silentAck: 'No reminder needed.',
      sosLevel: 0,
      source: params.source,
      tripId,
      dispatchedAt,
      apiReachable,
      apiConfirmed,
      offlineSmsQueued: false,
      audioBlackboxStarted,
      mode: 'backend',
    };
  }

  let offlineSmsQueued = false;
  const network = getLastKnownNetworkState();
  const networkOffline = network.isConnected === false;
  if (tripId && coordinates && (networkOffline || !apiReachable)) {
    try {
      await queueOfflineSmsFallback({
        tripId,
        lat: coordinates.lat,
        lng: coordinates.lng,
        riskLevel: 'high',
        riskScore: 100,
        trigger: networkOffline ? 'offline' : 'upload_failed',
        force: true,
      });
      offlineSmsQueued = true;
    } catch {
      offlineSmsQueued = false;
    }
  }

  const mode: SilentSosDispatchMode = !tripId
    ? 'local_test'
    : apiReachable
      ? 'backend'
      : 'offline_queue';

  updateSnapshot({
    lastTriggerAt: dispatchedAt,
    lastTriggerTripId: tripId,
    lastAck: silentAck,
    lastError: null,
  });

  return {
    triggered: true,
    silentAck,
    sosLevel: sosLevel > 0 ? sosLevel : 3,
    source: params.source,
    tripId,
    dispatchedAt,
    apiReachable,
    apiConfirmed,
    offlineSmsQueued,
    audioBlackboxStarted,
    mode,
  };
}

async function handleLiveTranscript(transcript: string, tripId: string): Promise<void> {
  try {
    if (!snapshot.initialized) {
      await initializeVoiceCodePhrase();
    }
    if (!snapshot.enabled || desiredTripId !== tripId) {
      return;
    }
    if (!transcriptMatchesCodePhrase(transcript, snapshot.codePhrase)) {
      return;
    }
    const now = Date.now();
    if (
      lastLiveTriggerTripId === tripId &&
      now - lastLiveTriggerAt < LIVE_MATCH_COOLDOWN_MS
    ) {
      return;
    }
    lastLiveTriggerTripId = tripId;
    lastLiveTriggerAt = now;

    const context = tripContext.tripId === tripId ? tripContext : { lat: null, lng: null };
    const result = await dispatchSilentSos({
      transcript,
      tripId,
      lat: context.lat,
      lng: context.lng,
      source: 'live_listener',
    });
    if (!result.triggered) {
      lastLiveTriggerAt = 0;
    }
  } catch (error) {
    updateSnapshot({ lastError: errorMessage(error) });
  }
}

export async function simulateSpokenPhrase(
  options: {
    transcript?: string;
    tripId?: string | null;
    lat?: number | null;
    lng?: number | null;
    apiBaseUrl?: string;
  } = {},
): Promise<SilentSosDispatchResult> {
  if (!snapshot.initialized) {
    await initializeVoiceCodePhrase();
  }
  const transcript =
    options.transcript && options.transcript.trim()
      ? options.transcript.trim()
      : snapshot.codePhrase;
  const tripId = options.tripId && options.tripId.trim() ? options.tripId.trim() : null;
  const dispatchedAt = new Date().toISOString();

  if (!transcriptMatchesCodePhrase(transcript, snapshot.codePhrase)) {
    return {
      triggered: false,
      silentAck: 'No reminder needed.',
      sosLevel: 0,
      source: 'simulated_test',
      tripId,
      dispatchedAt,
      apiReachable: false,
      apiConfirmed: false,
      offlineSmsQueued: false,
      audioBlackboxStarted: false,
      mode: tripId ? 'backend' : 'local_test',
    };
  }

  return dispatchSilentSos({
    transcript,
    tripId,
    lat: options.lat,
    lng: options.lng,
    apiBaseUrl: options.apiBaseUrl,
    source: 'simulated_test',
  });
}
