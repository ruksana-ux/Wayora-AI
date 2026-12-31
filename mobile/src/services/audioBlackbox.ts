import { Audio } from 'expo-av';
import { API_BASE_URL } from '../config/api';

export const AUDIO_CHUNK_DURATION_MS = 15_000;
export const AUDIO_CHUNK_DURATION_SECONDS = 15;

export type AudioBlackboxStatus = 'standby' | 'recording';

export interface AudioBlackboxSnapshot {
  active: boolean;
  status: AudioBlackboxStatus;
  tripId: string | null;
  riskLevel: string | null;
  uploadedChunks: number;
  lastUploadedChunkId: string | null;
  lastChecksum: string | null;
  lastError: string | null;
  lastUpdatedAt: number | null;
}

export type AudioBlackboxListener = (snapshot: AudioBlackboxSnapshot) => void;

function createInitialSnapshot(): AudioBlackboxSnapshot {
  return {
    active: false,
    status: 'standby',
    tripId: null,
    riskLevel: null,
    uploadedChunks: 0,
    lastUploadedChunkId: null,
    lastChecksum: null,
    lastError: null,
    lastUpdatedAt: null,
  };
}

let snapshot: AudioBlackboxSnapshot = createInitialSnapshot();
let generation = 0;
let loopPromise: Promise<void> | null = null;
let wakeResolver: (() => void) | null = null;
let retryBlockedKey: string | null = null;
let retryBlockedUntil = 0;
let forcedTripId: string | null = null;
let forcedUntil = 0;

export const SILENT_SOS_AUDIO_HOLD_MS = 90_000;

const listeners = new Set<AudioBlackboxListener>();

function emit(patch: Partial<AudioBlackboxSnapshot>): void {
  snapshot = { ...snapshot, ...patch };
  const current = { ...snapshot };
  listeners.forEach((listener) => {
    try {
      listener(current);
    } catch {
      // A UI listener must never break the recording loop.
    }
  });
}

export function isElevatedRiskLevel(riskLevel: string | null | undefined): boolean {
  if (typeof riskLevel !== 'string') {
    return false;
  }
  const normalized = riskLevel.trim().toLowerCase();
  return (
    normalized === 'medium' ||
    normalized === 'high' ||
    normalized === 'level-2' ||
    normalized === 'level-3' ||
    normalized === 'level 2' ||
    normalized === 'level 3'
  );
}

export function getAudioBlackboxSnapshot(): AudioBlackboxSnapshot {
  return { ...snapshot };
}

export function subscribeToAudioBlackbox(listener: AudioBlackboxListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function formatAudioBlackboxLabel(
  current: AudioBlackboxSnapshot = snapshot,
): string {
  return current.active || current.status === 'recording'
    ? 'Audio Blackbox: Recording 15s Chunk'
    : 'Audio Blackbox: Standby';
}

function wakeChunkWindow(): void {
  const resolver = wakeResolver;
  wakeResolver = null;
  if (resolver) {
    resolver();
  }
}

function waitForChunkWindow(ms: number): Promise<void> {
  return new Promise((resolve) => {
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const finish = () => {
      if (settled) {
        return;
      }
      settled = true;
      if (timer !== null) {
        clearTimeout(timer);
      }
      if (wakeResolver === finish) {
        wakeResolver = null;
      }
      resolve();
    };
    timer = setTimeout(finish, ms);
    wakeResolver = finish;
  });
}

async function stopRecordingQuietly(rec: Audio.Recording | null): Promise<void> {
  if (!rec) {
    return;
  }
  try {
    await rec.stopAndUnloadAsync();
  } catch {
    // Best-effort cleanup of a partial recording.
  }
}

interface AudioChunkUploadResponse {
  chunk_id?: string;
  sha256_checksum?: string;
  sequence_num?: number;
}

async function uploadAmbientChunk(
  tripId: string,
  fileUri: string,
  sessionGeneration: number,
): Promise<void> {
  const form = new FormData();
  form.append(
    'file',
    {
      uri: fileUri,
      name: `ambient-${Date.now()}.m4a`,
      type: 'audio/m4a',
    } as unknown as Blob,
  );
  form.append('duration_ms', String(AUDIO_CHUNK_DURATION_MS));
  form.append('content_type', 'audio/m4a');

  const response = await fetch(`${API_BASE_URL}/api/trips/${tripId}/audio-chunks`, {
    method: 'POST',
    body: form,
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(
      `Audio chunk upload failed (${response.status})${detail ? `: ${detail.slice(0, 140)}` : ''}`,
    );
  }

  const body = (await response.json().catch(() => ({}))) as AudioChunkUploadResponse;
  if (sessionGeneration !== generation || !snapshot.active || snapshot.tripId !== tripId) {
    return;
  }
  emit({
    uploadedChunks: snapshot.uploadedChunks + 1,
    lastUploadedChunkId: body.chunk_id ?? snapshot.lastUploadedChunkId,
    lastChecksum: body.sha256_checksum ?? snapshot.lastChecksum,
    lastError: null,
    lastUpdatedAt: Date.now(),
  });
}

async function runRecordingLoop(
  tripId: string,
  riskLevel: string,
  sessionGeneration: number,
): Promise<void> {
  let recording: Audio.Recording | null = null;
  try {
    const existingPermission = await Audio.getPermissionsAsync();
    let granted = existingPermission.granted;
    if (!granted && existingPermission.canAskAgain) {
      const requested = await Audio.requestPermissionsAsync();
      granted = requested.granted;
    }
    if (!granted) {
      throw new Error(
        'Microphone permission is required for the encrypted ambient audio blackbox.',
      );
    }
    if (sessionGeneration !== generation || !snapshot.active) {
      return;
    }

    await Audio.setAudioModeAsync({
      allowsRecordingIOS: true,
      playsInSilentModeIOS: true,
      staysActiveInBackground: false,
      shouldDuckAndroid: true,
      playThroughEarpieceAndroid: false,
    });

    while (
      snapshot.active &&
      snapshot.tripId === tripId &&
      generation === sessionGeneration
    ) {
      try {
        recording = new Audio.Recording();
        await recording.prepareToRecordAsync(Audio.RecordingOptionsPresets.HIGH_QUALITY);
        await recording.startAsync();

        if (
          !snapshot.active ||
          snapshot.tripId !== tripId ||
          generation !== sessionGeneration
        ) {
          await recording.stopAndUnloadAsync().catch(() => undefined);
          recording = null;
          break;
        }

        await waitForChunkWindow(AUDIO_CHUNK_DURATION_MS);

        if (
          !snapshot.active ||
          snapshot.tripId !== tripId ||
          generation !== sessionGeneration
        ) {
          await recording.stopAndUnloadAsync().catch(() => undefined);
          recording = null;
          break;
        }

        await recording.stopAndUnloadAsync();
        const fileUri = recording.getURI();
        recording = null;
        if (!fileUri) {
          throw new Error('Ambient audio recording produced no file URI.');
        }
        if (
          !snapshot.active ||
          snapshot.tripId !== tripId ||
          generation !== sessionGeneration
        ) {
          break;
        }
        await uploadAmbientChunk(tripId, fileUri, sessionGeneration);
      } catch (error) {
        if (recording) {
          await recording.stopAndUnloadAsync().catch(() => undefined);
          recording = null;
        }
        if (
          !snapshot.active ||
          snapshot.tripId !== tripId ||
          generation !== sessionGeneration
        ) {
          break;
        }
        const detail = error instanceof Error ? error.message : 'Audio chunk recording failed';
        emit({ lastError: detail, lastUpdatedAt: Date.now() });
        // Retry after a short interruptible backoff while elevated risk persists.
        await waitForChunkWindow(3_000);
      }
    }
  } catch (error) {
    if (generation === sessionGeneration) {
      const detail = error instanceof Error ? error.message : 'Audio blackbox failed to start';
      retryBlockedKey = `${tripId}:${riskLevel}`;
      retryBlockedUntil = Date.now() + 10_000;
      emit({
        active: false,
        status: 'standby',
        tripId: null,
        riskLevel: null,
        lastError: detail,
        lastUpdatedAt: Date.now(),
      });
    }
  } finally {
    await stopRecordingQuietly(recording);
  }
}

export async function stopAudioBlackbox(): Promise<AudioBlackboxSnapshot> {
  generation += 1;
  forcedTripId = null;
  forcedUntil = 0;
  const pendingLoop = loopPromise;
  const wasActive = snapshot.active;
  wakeChunkWindow();

  if (wasActive) {
    emit({
      active: false,
      status: 'standby',
      tripId: null,
      riskLevel: null,
      lastUpdatedAt: Date.now(),
    });
  }

  if (pendingLoop) {
    try {
      await pendingLoop;
    } catch {
      // Stop must always complete cleanly.
    }
    if (loopPromise === pendingLoop) {
      loopPromise = null;
    }
  }

  await Audio.setAudioModeAsync({
    allowsRecordingIOS: false,
    staysActiveInBackground: false,
  }).catch(() => undefined);

  return { ...snapshot };
}

export async function syncAudioBlackboxForRisk(
  tripId: string | null,
  riskLevel: string | null | undefined,
  options?: { force?: boolean; holdMs?: number },
): Promise<AudioBlackboxSnapshot> {
  const now = Date.now();
  let normalizedRisk =
    typeof riskLevel === 'string' ? riskLevel.trim().toLowerCase() : null;
  if (options?.force && tripId) {
    forcedTripId = tripId;
    forcedUntil = now + Math.max(1_000, options.holdMs ?? SILENT_SOS_AUDIO_HOLD_MS);
  }
  let shouldRecord = Boolean(tripId) && isElevatedRiskLevel(normalizedRisk);
  if (!shouldRecord && tripId && forcedTripId === tripId && forcedUntil > now) {
    shouldRecord = true;
    normalizedRisk = 'high';
  }

  if (!shouldRecord) {
    if (forcedTripId && (forcedTripId !== tripId || forcedUntil <= now)) {
      forcedTripId = null;
      forcedUntil = 0;
    }
    if (snapshot.active || loopPromise || snapshot.status === 'recording') {
      return stopAudioBlackbox();
    }
    return { ...snapshot };
  }

  const activeTripId = tripId as string;
  const normalizedRiskValue = normalizedRisk as string;

  if (snapshot.active && snapshot.tripId === activeTripId) {
    if (snapshot.riskLevel !== normalizedRiskValue) {
      emit({ riskLevel: normalizedRiskValue, lastUpdatedAt: Date.now() });
    }
    return { ...snapshot };
  }

  if (snapshot.active || loopPromise) {
    await stopAudioBlackbox();
  }

  const retryKey = `${activeTripId}:${normalizedRiskValue}`;
  if (retryBlockedKey === retryKey && Date.now() < retryBlockedUntil) {
    return { ...snapshot };
  }
  retryBlockedKey = null;

  generation += 1;
  const sessionGeneration = generation;
  emit({
    active: true,
    status: 'recording',
    tripId: activeTripId,
    riskLevel: normalizedRiskValue,
    uploadedChunks: 0,
    lastUploadedChunkId: null,
    lastChecksum: null,
    lastError: null,
    lastUpdatedAt: Date.now(),
  });

  let startedLoop: Promise<void> | null = null;
  startedLoop = runRecordingLoop(
    activeTripId,
    normalizedRiskValue,
    sessionGeneration,
  ).finally(() => {
    if (loopPromise === startedLoop) {
      loopPromise = null;
    }
  });
  loopPromise = startedLoop;

  return { ...snapshot };
}
