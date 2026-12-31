import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';
import { API_BASE_URL } from '../config/api';

export const SOS_NOTIFICATION_CHANNEL_ID = 'wayora_sos_alerts';
export const SOS_NOTIFICATION_CHANNEL_NAME = 'Wayora SOS Alerts';
export const SOS_VIBRATION_PATTERN = [0, 500, 250, 500, 250, 1000];
export const BACKGROUND_NOTIFICATION_TASK = 'wayora-background-notification';

const PUSH_STATUS_STORAGE_KEY = '@wayora/mobile/push-registration-v1';
const LAST_PUSH_ALERT_STORAGE_KEY = '@wayora/mobile/last-push-alert-v1';
const REGISTER_TIMEOUT_MS = 7_000;

export type PushRegistrationStatus =
  | 'pending'
  | 'registered'
  | 'permission_denied'
  | 'simulator'
  | 'token_unavailable'
  | 'registration_failed';

export type IncomingPushSource = 'foreground' | 'background' | 'response' | 'local_preview';

export interface PushRegistrationState {
  status: PushRegistrationStatus;
  detail: string;
  permissionGranted: boolean;
  platform: string;
  tokenPreview: string | null;
  backendUrl: string;
  updatedAt: string;
}

export interface IncomingPushAlert {
  id: string;
  title: string;
  body: string;
  data: Record<string, string>;
  riskLevel: string | null;
  emergencyLevel: number;
  tripId: string | null;
  receivedAt: string;
  source: IncomingPushSource;
}

const VALID_STATUSES: PushRegistrationStatus[] = [
  'pending',
  'registered',
  'permission_denied',
  'simulator',
  'token_unavailable',
  'registration_failed',
];

let currentPushStatus: PushRegistrationState = {
  status: 'pending',
  detail: 'Checking notification permission and device push token...',
  permissionGranted: false,
  platform: Platform.OS,
  tokenPreview: null,
  backendUrl: API_BASE_URL,
  updatedAt: new Date().toISOString(),
};

let lastPushAlert: IncomingPushAlert | null = null;
let hydrated = false;
let runtimeSetupStarted = false;
let runtimeSetupPromise: Promise<void> | null = null;
let registrationPromise: Promise<PushRegistrationState> | null = null;
let listenersRegistered = false;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function toText(value: unknown): string | undefined {
  if (typeof value === 'string') {
    const trimmed = value.trim();
    return trimmed ? trimmed : undefined;
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value);
  }
  return undefined;
}

function maskToken(token: string): string {
  if (!token) {
    return '****';
  }
  if (token.length <= 8) {
    return `${token.slice(0, 2)}…${token.slice(-2)}`;
  }
  return `${token.slice(0, 4)}…${token.slice(-4)}`;
}

function parseDataRecord(raw: Record<string, unknown>): Record<string, string> {
  const source: Record<string, unknown> = { ...raw };
  const dataString = toText(raw.dataString);
  if (dataString) {
    try {
      const parsed: unknown = JSON.parse(dataString);
      if (isRecord(parsed)) {
        for (const [key, value] of Object.entries(parsed)) {
          if (source[key] === undefined) {
            source[key] = value;
          }
        }
      }
    } catch {
      // Ignore malformed dataString; keep other fields.
    }
  }
  const data: Record<string, string> = {};
  for (const [key, value] of Object.entries(source)) {
    if (key === 'dataString') {
      continue;
    }
    const text = toText(value);
    if (text !== undefined) {
      data[key] = text;
    }
  }
  return data;
}

function buildIncomingAlert(params: {
  title?: unknown;
  body?: unknown;
  rawData?: Record<string, unknown>;
  source: IncomingPushSource;
}): IncomingPushAlert {
  const data = parseDataRecord(params.rawData ?? {});
  const riskLevelRaw = (data.risk_level ?? '').toLowerCase();
  const riskLevel = riskLevelRaw || null;
  const parsedLevel = Number.parseInt(data.emergency_level ?? '', 10);
  const emergencyLevel = Number.isFinite(parsedLevel)
    ? parsedLevel
    : riskLevel === 'high'
      ? 3
      : riskLevel === 'medium'
        ? 2
        : 1;
  const alertKind = data.alert_kind || (data.type === 'user_sos' ? 'SOS Alert' : 'Safety Alert');
  const fallbackTitle =
    emergencyLevel >= 2
      ? `Wayora AI Level-${emergencyLevel} ${alertKind}`
      : 'Wayora AI Safety Alert';
  const title = toText(params.title) ?? fallbackTitle;
  const tripSuffix = data.trip_id ? ` on trip ${data.trip_id.slice(0, 12)}` : '';
  const fallbackBody = `Level-${emergencyLevel} ${(riskLevel ?? 'risk').toUpperCase()} alert${tripSuffix}. Open Wayora AI and check in.`;
  const body = toText(params.body) ?? fallbackBody;

  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    title,
    body,
    data,
    riskLevel,
    emergencyLevel,
    tripId: data.trip_id ?? null,
    receivedAt: new Date().toISOString(),
    source: params.source,
  };
}

function alertFromNotification(
  notification: Notifications.Notification,
  source: IncomingPushSource,
): IncomingPushAlert {
  const content = notification.request.content;
  const rawData = isRecord(content.data) ? content.data : {};
  return buildIncomingAlert({
    title: content.title,
    body: content.body,
    rawData,
    source,
  });
}

function pickNotificationText(
  notification: Record<string, unknown> | null,
  key: 'title' | 'body',
): string | undefined {
  if (!notification) {
    return undefined;
  }
  const direct = toText(notification[key]);
  if (direct) {
    return direct;
  }
  const nested = notification.notification;
  if (isRecord(nested)) {
    const nestedValue = toText(nested[key]);
    if (nestedValue) {
      return nestedValue;
    }
  }
  const request = notification.request;
  if (isRecord(request) && isRecord(request.content)) {
    const requestValue = toText(request.content[key]);
    if (requestValue) {
      return requestValue;
    }
  }
  return undefined;
}

function pickNotificationData(
  notification: Record<string, unknown> | null,
  taskData: Record<string, unknown>,
): Record<string, unknown> {
  const merged: Record<string, unknown> = {};
  if (notification && isRecord(notification.data)) {
    Object.assign(merged, notification.data);
  }
  if (notification && isRecord(notification.notification) && isRecord(notification.notification.data)) {
    Object.assign(merged, notification.notification.data);
  }
  Object.assign(merged, taskData);
  return merged;
}

async function persistLastAlert(alert: IncomingPushAlert): Promise<void> {
  lastPushAlert = alert;
  try {
    await AsyncStorage.setItem(LAST_PUSH_ALERT_STORAGE_KEY, JSON.stringify(alert));
  } catch {
    // In-memory alert is still available for this session.
  }
}

async function persistPushStatus(state: PushRegistrationState): Promise<void> {
  currentPushStatus = state;
  try {
    await AsyncStorage.setItem(PUSH_STATUS_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Status remains available in memory.
  }
}

export async function configureSosNotificationChannel(): Promise<void> {
  if (Platform.OS !== 'android') {
    return;
  }
  try {
    await Notifications.setNotificationChannelAsync(SOS_NOTIFICATION_CHANNEL_ID, {
      name: SOS_NOTIFICATION_CHANNEL_NAME,
      description:
        'High-priority SOS and safety alerts that light up the lock screen and play sound and vibration.',
      importance: Notifications.AndroidImportance.MAX,
      sound: 'default',
      vibrationPattern: SOS_VIBRATION_PATTERN,
      enableVibrate: true,
      enableLights: true,
      lightColor: '#F97316',
      lockscreenVisibility: Notifications.AndroidNotificationVisibility.PUBLIC,
      showBadge: true,
      bypassDnd: false,
    });
  } catch {
    // Channel setup can fail on web or unsupported runtimes; registration continues.
  }
}

async function presentLocalSosNotification(alert: IncomingPushAlert): Promise<void> {
  try {
    await configureSosNotificationChannel();
    await Notifications.scheduleNotificationAsync({
      content: {
        title: alert.title,
        body: alert.body,
        data: alert.data,
        sound: 'default',
        priority: 'max',
        vibrate: SOS_VIBRATION_PATTERN,
        color: '#F97316',
        autoDismiss: true,
      },
      trigger: Platform.OS === 'android' ? { channelId: SOS_NOTIFICATION_CHANNEL_ID } : null,
    });
  } catch {
    // Persisted alert still surfaces in-app if local display is unavailable.
  }
}

// Foreground presentation: show banner/list and play sound even while the app is open.
try {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
      priority: Notifications.AndroidNotificationPriority.MAX,
    }),
  });
} catch {
  // Notification handler unavailable (for example on web).
}

// Background / terminated task: store the alert payload and present data-only
// SOS payloads on the high-importance channel.
try {
  TaskManager.defineTask<Notifications.NotificationTaskPayload>(
    BACKGROUND_NOTIFICATION_TASK,
    async ({ data, error }) => {
      if (error || !isRecord(data)) {
        return Notifications.BackgroundNotificationTaskResult.NoData;
      }
      try {
        if ('actionIdentifier' in data && isRecord(data.notification)) {
          const alert = alertFromNotification(
            data.notification as unknown as Notifications.Notification,
            'response',
          );
          await persistLastAlert(alert);
          return Notifications.BackgroundNotificationTaskResult.NewData;
        }

        const payloadRecord = data as Record<string, unknown>;
        const notification = isRecord(payloadRecord.notification)
          ? payloadRecord.notification
          : null;
        const taskData = isRecord(payloadRecord.data) ? payloadRecord.data : {};
        const rawData = pickNotificationData(notification, taskData);
        const title = pickNotificationText(notification, 'title');
        const body = pickNotificationText(notification, 'body');
        const alert = buildIncomingAlert({
          title,
          body,
          rawData,
          source: 'background',
        });
        await persistLastAlert(alert);

        if (!title && !body) {
          // Data-only / headless delivery: present a local high-priority SOS
          // notification on the channel so it appears on the lock screen.
          await presentLocalSosNotification(alert);
        }
        return Notifications.BackgroundNotificationTaskResult.NewData;
      } catch {
        return Notifications.BackgroundNotificationTaskResult.NoData;
      }
    },
  );
} catch {
  // TaskManager is unavailable on some runtimes; foreground handling still works.
}

function registerForegroundListeners(): void {
  if (listenersRegistered) {
    return;
  }
  listenersRegistered = true;
  try {
    Notifications.addNotificationReceivedListener((notification) => {
      const alert = alertFromNotification(notification, 'foreground');
      void persistLastAlert(alert);
    });
    Notifications.addNotificationResponseReceivedListener((response) => {
      const alert = alertFromNotification(response.notification, 'response');
      void persistLastAlert(alert);
    });
  } catch {
    // Listeners can be unavailable on web; persisted status still works.
  }
}

async function registerBackgroundTask(): Promise<void> {
  if (Platform.OS === 'web') {
    return;
  }
  try {
    const available = await TaskManager.isAvailableAsync();
    if (!available) {
      return;
    }
    const alreadyRegistered = await TaskManager.isTaskRegisteredAsync(BACKGROUND_NOTIFICATION_TASK);
    if (!alreadyRegistered) {
      await Notifications.registerTaskAsync(BACKGROUND_NOTIFICATION_TASK);
    }
  } catch {
    // Background notification tasks require a native dev build and may be
    // unavailable in Expo Go or emulators; ignore gracefully.
  }
}

function allowsNotifications(permission: Notifications.NotificationPermissionsStatus): boolean {
  if (permission.granted) {
    return true;
  }
  return (
    permission.ios?.status === Notifications.IosAuthorizationStatus.PROVISIONAL ||
    permission.ios?.status === Notifications.IosAuthorizationStatus.EPHEMERAL
  );
}

async function hydratePersistedState(): Promise<void> {
  if (hydrated) {
    return;
  }
  hydrated = true;
  try {
    const [rawStatus, rawAlert] = await Promise.all([
      AsyncStorage.getItem(PUSH_STATUS_STORAGE_KEY),
      AsyncStorage.getItem(LAST_PUSH_ALERT_STORAGE_KEY),
    ]);
    if (rawStatus) {
      const parsed: unknown = JSON.parse(rawStatus);
      if (isRecord(parsed) && VALID_STATUSES.includes(parsed.status as PushRegistrationStatus)) {
        currentPushStatus = {
          status: parsed.status as PushRegistrationStatus,
          detail: typeof parsed.detail === 'string' ? parsed.detail : currentPushStatus.detail,
          permissionGranted: Boolean(parsed.permissionGranted),
          platform: typeof parsed.platform === 'string' ? parsed.platform : Platform.OS,
          tokenPreview: typeof parsed.tokenPreview === 'string' ? parsed.tokenPreview : null,
          backendUrl: typeof parsed.backendUrl === 'string' ? parsed.backendUrl : API_BASE_URL,
          updatedAt:
            typeof parsed.updatedAt === 'string' ? parsed.updatedAt : currentPushStatus.updatedAt,
        };
      }
    }
    if (rawAlert && !lastPushAlert) {
      const parsed: unknown = JSON.parse(rawAlert);
      if (
        isRecord(parsed) &&
        typeof parsed.title === 'string' &&
        typeof parsed.body === 'string' &&
        typeof parsed.receivedAt === 'string'
      ) {
        lastPushAlert = {
          id: typeof parsed.id === 'string' ? parsed.id : `${Date.now()}`,
          title: parsed.title,
          body: parsed.body,
          data: isRecord(parsed.data) ? parseDataRecord(parsed.data) : {},
          riskLevel: typeof parsed.riskLevel === 'string' ? parsed.riskLevel : null,
          emergencyLevel: typeof parsed.emergencyLevel === 'number' ? parsed.emergencyLevel : 1,
          tripId: typeof parsed.tripId === 'string' ? parsed.tripId : null,
          receivedAt: parsed.receivedAt,
          source: 'background',
        };
      }
    }
  } catch {
    // Fall back to in-memory defaults if persisted data is corrupt.
  }
}

async function ensureRuntimeSetup(): Promise<void> {
  if (runtimeSetupStarted && runtimeSetupPromise) {
    return runtimeSetupPromise;
  }
  runtimeSetupStarted = true;
  runtimeSetupPromise = (async () => {
    await configureSosNotificationChannel();
    registerForegroundListeners();
    await registerBackgroundTask();
  })();
  return runtimeSetupPromise;
}

async function registerDeviceTokenWithBackend(
  deviceToken: string,
  platform: 'android' | 'ios',
): Promise<{ ok: boolean; detail: string }> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), REGISTER_TIMEOUT_MS);
  try {
    const response = await fetch(`${API_BASE_URL}/api/devices/register`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        device_token: deviceToken,
        platform,
      }),
      signal: controller.signal,
    });
    if (!response.ok) {
      const body = await response.text().catch(() => '');
      return {
        ok: false,
        detail: `Backend registration returned HTTP ${response.status}${body ? `: ${body.slice(0, 120)}` : ''}`,
      };
    }
    return { ok: true, detail: 'Device push token registered with Wayora AI backend.' };
  } catch (error) {
    const message =
      error instanceof Error && error.name === 'AbortError'
        ? 'Backend registration timed out'
        : error instanceof Error
          ? error.message
          : 'Unknown network error';
    return { ok: false, detail: `Backend registration failed: ${message}` };
  } finally {
    clearTimeout(timeout);
  }
}

async function runRegistration(): Promise<PushRegistrationState> {
  const now = new Date().toISOString();
  const base = {
    permissionGranted: false,
    platform: Platform.OS,
    tokenPreview: null as string | null,
    backendUrl: API_BASE_URL,
    updatedAt: now,
  };

  try {
    let permission: Notifications.NotificationPermissionsStatus;
    try {
      permission = await Notifications.getPermissionsAsync();
    } catch {
      const state: PushRegistrationState = {
        ...base,
        status: 'token_unavailable',
        detail:
          'Notification permissions are unavailable in this runtime. Local alerts and offline SMS fallback remain ready.',
      };
      await persistPushStatus(state);
      return state;
    }

    if (!allowsNotifications(permission) && permission.canAskAgain !== false) {
      try {
        permission = await Notifications.requestPermissionsAsync();
      } catch {
        // Keep current permissions and handle below.
      }
    }

    const permissionGranted = allowsNotifications(permission);
    if (!permissionGranted) {
      const state: PushRegistrationState = {
        ...base,
        status: 'permission_denied',
        permissionGranted: false,
        detail:
          'Notification permission was not granted. Enable notifications in system settings to receive high-priority SOS alerts.',
      };
      await persistPushStatus(state);
      return state;
    }

    if (Platform.OS === 'web') {
      const state: PushRegistrationState = {
        ...base,
        status: 'token_unavailable',
        permissionGranted: true,
        detail: 'FCM device push tokens are only available on Android and iOS native builds.',
      };
      await persistPushStatus(state);
      return state;
    }

    if (!Device.isDevice) {
      const state: PushRegistrationState = {
        ...base,
        status: 'simulator',
        permissionGranted: true,
        detail:
          'Emulator/simulator detected: no FCM device token. Foreground alerts, local channel, and offline SIM SMS fallback remain ready.',
      };
      await persistPushStatus(state);
      return state;
    }

    let deviceToken = '';
    try {
      const token = await Notifications.getDevicePushTokenAsync();
      deviceToken = typeof token.data === 'string' ? token.data : '';
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unknown token error';
      const state: PushRegistrationState = {
        ...base,
        status: 'token_unavailable',
        permissionGranted: true,
        detail: `Push token unavailable on this build (${message.slice(0, 140)}). Offline SMS fallback remains ready.`,
      };
      await persistPushStatus(state);
      return state;
    }

    if (!deviceToken.trim()) {
      const state: PushRegistrationState = {
        ...base,
        status: 'token_unavailable',
        permissionGranted: true,
        detail: 'Native push token was empty. Offline SMS fallback remains ready.',
      };
      await persistPushStatus(state);
      return state;
    }

    const tokenPreview = maskToken(deviceToken);
    const platform: 'android' | 'ios' = Platform.OS === 'ios' ? 'ios' : 'android';
    const registration = await registerDeviceTokenWithBackend(deviceToken, platform);

    const state: PushRegistrationState = {
      ...base,
      status: registration.ok ? 'registered' : 'registration_failed',
      permissionGranted: true,
      tokenPreview,
      detail: registration.detail,
    };
    await persistPushStatus(state);
    return state;
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown error';
    const state: PushRegistrationState = {
      ...base,
      status: 'registration_failed',
      permissionGranted: false,
      detail: `Push registration failed: ${message.slice(0, 160)}`,
    };
    await persistPushStatus(state);
    return state;
  }
}

export async function initializePushNotifications(): Promise<PushRegistrationState> {
  await ensureRuntimeSetup();
  await hydratePersistedState();
  if (registrationPromise) {
    return registrationPromise;
  }
  registrationPromise = runRegistration().finally(() => {
    registrationPromise = null;
  });
  return registrationPromise;
}

export async function retryPushRegistration(): Promise<PushRegistrationState> {
  return initializePushNotifications();
}

export function getPushNotificationStatus(): PushRegistrationState {
  return currentPushStatus;
}

export function getLastPushAlert(): IncomingPushAlert | null {
  return lastPushAlert;
}

export function formatPushStatusLabel(status: PushRegistrationStatus): string {
  switch (status) {
    case 'registered':
      return 'Registered';
    case 'permission_denied':
      return 'Notification permission denied';
    case 'simulator':
      return 'Simulator / emulator fallback';
    case 'token_unavailable':
      return 'Push token unavailable';
    case 'registration_failed':
      return 'Backend registration failed';
    default:
      return 'Checking...';
  }
}
