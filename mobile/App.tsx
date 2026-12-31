import { StatusBar } from 'expo-status-bar';
import * as Location from 'expo-location';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  AppState,
  Linking,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import LocationDisclosureModal, {
  getLocationConsent,
} from './src/components/LocationDisclosureModal';
import type { DisclosureResult } from './src/components/LocationDisclosureModal';
import {
  API_BASE_URL,
  FOREGROUND_NOTIFICATION_BODY,
  FOREGROUND_NOTIFICATION_TITLE,
  createDefaultTrackingSnapshot,
  getModeLabel,
  getTrackingSnapshot,
  startTripTracking,
  stopTripTracking,
  syncAdaptivePolling,
} from './src/services/locationTracker';
import type { TrackingSnapshot } from './src/services/locationTracker';

type PermissionState = 'granted' | 'denied' | 'undetermined';

interface PermissionStatusState {
  foreground: PermissionState;
  background: PermissionState;
}

interface TripEndpoints {
  origin: { lat: number; lng: number };
  destination: { lat: number; lng: number };
  destinationLabel: string;
}

function normalizePermission(status: string): PermissionState {
  if (status === 'granted') {
    return 'granted';
  }
  if (status === 'denied') {
    return 'denied';
  }
  return 'undetermined';
}

function formatPermission(status: PermissionState): string {
  if (status === 'granted') {
    return 'Granted';
  }
  if (status === 'denied') {
    return 'Denied';
  }
  return 'Not requested';
}

async function resolveTripEndpoints(): Promise<TripEndpoints> {
  try {
    const position = await Location.getCurrentPositionAsync({
      accuracy: Location.Accuracy.Balanced,
    });
    const originLat = position.coords.latitude;
    const originLng = position.coords.longitude;
    if (Number.isFinite(originLat) && Number.isFinite(originLng)) {
      const origin = {
        lat: Number(originLat.toFixed(6)),
        lng: Number(originLng.toFixed(6)),
      };
      return {
        origin,
        destination: {
          lat: Number(Math.min(89.9, origin.lat + 0.02).toFixed(6)),
          lng: Number(Math.min(179.9, origin.lng + 0.02).toFixed(6)),
        },
        destinationLabel: 'Demo destination',
      };
    }
  } catch {
    // Fall through to a deterministic sample route when no GPS fix is available.
  }

  return {
    origin: { lat: 12.9352, lng: 77.6245 },
    destination: { lat: 12.9716, lng: 77.5946 },
    destinationLabel: 'Bengaluru MG Road',
  };
}

function PermissionRow({ label, status }: { label: string; status: PermissionState }) {
  const granted = status === 'granted';
  const dotColor = granted ? '#2DD4BF' : status === 'denied' ? '#F87171' : '#FBBF24';
  return (
    <View style={styles.permissionRow}>
      <View style={[styles.statusDot, { backgroundColor: dotColor }]} />
      <Text style={styles.permissionLabel}>{label}</Text>
      <Text
        style={[
          styles.permissionValue,
          granted ? styles.permissionGranted : styles.permissionPending,
        ]}
      >
        {formatPermission(status)}
      </Text>
    </View>
  );
}

export default function App() {
  const [snapshot, setSnapshot] = useState<TrackingSnapshot>(() =>
    createDefaultTrackingSnapshot(),
  );
  const [permissions, setPermissions] = useState<PermissionStatusState>({
    foreground: 'undetermined',
    background: 'undetermined',
  });
  const [disclosureVisible, setDisclosureVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [activeTripId, setActiveTripId] = useState<string | null>(null);
  const [message, setMessage] = useState(
    'Accept the location disclosure to enable background trip monitoring.',
  );

  const refreshRuntimeState = useCallback(async () => {
    try {
      const [nextSnapshot, foreground, background] = await Promise.all([
        getTrackingSnapshot(),
        Location.getForegroundPermissionsAsync(),
        Location.getBackgroundPermissionsAsync(),
      ]);
      setSnapshot(nextSnapshot);
      setPermissions({
        foreground: normalizePermission(foreground.status),
        background: normalizePermission(background.status),
      });
      if (nextSnapshot.active) {
        await syncAdaptivePolling();
      }
    } catch {
      // Keep the last known state if a refresh fails transiently.
    }
  }, []);

  useEffect(() => {
    let mounted = true;

    const bootstrap = async () => {
      const consent = await getLocationConsent();
      if (mounted) {
        setDisclosureVisible(consent?.status !== 'accepted');
      }
      await refreshRuntimeState();
    };

    void bootstrap();
    const timer = setInterval(() => {
      void refreshRuntimeState();
    }, 1000);
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        void refreshRuntimeState();
      }
    });

    return () => {
      mounted = false;
      clearInterval(timer);
      subscription.remove();
    };
  }, [refreshRuntimeState]);

  const handleDisclosureComplete = useCallback(
    async (result: DisclosureResult) => {
      setDisclosureVisible(false);
      await refreshRuntimeState();
      if (result.status === 'not_now') {
        setMessage(
          'Location disclosure dismissed. Monitoring stays off until you accept the disclosure.',
        );
      } else if (result.foregroundGranted && result.backgroundGranted) {
        setMessage(
          'Location disclosure accepted. Foreground and background monitoring are ready.',
        );
      } else {
        setMessage(
          'Disclosure accepted. Grant both foreground and background location to start monitoring.',
        );
      }
    },
    [refreshRuntimeState],
  );

  const handleStartTrip = useCallback(async () => {
    if (busy || snapshot.active) {
      return;
    }

    const [consent, foreground, background] = await Promise.all([
      getLocationConsent(),
      Location.getForegroundPermissionsAsync(),
      Location.getBackgroundPermissionsAsync(),
    ]);

    if (
      consent?.status !== 'accepted' ||
      foreground.status !== 'granted' ||
      background.status !== 'granted'
    ) {
      setMessage(
        'Review and accept the location disclosure and allow foreground and background location before starting.',
      );
      setDisclosureVisible(true);
      return;
    }

    setBusy(true);
    setMessage('Creating trip and starting the Android foreground GPS service...');
    try {
      const endpoints = await resolveTripEndpoints();
      const response = await fetch(`${API_BASE_URL}/api/trips`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          origin: endpoints.origin,
          destination: endpoints.destination,
          destination_label: endpoints.destinationLabel,
          solo_mode: true,
        }),
      });

      if (!response.ok) {
        const detail = await response.text().catch(() => '');
        throw new Error(
          `Trip API ${response.status}${detail ? `: ${detail.slice(0, 140)}` : ''}`,
        );
      }

      const trip = (await response.json()) as { trip_id?: string };
      if (!trip.trip_id) {
        throw new Error('Trip API did not return a trip_id');
      }

      await startTripTracking(trip.trip_id);
      setActiveTripId(trip.trip_id);
      setMessage(
        'Trip active. Wayora AI is monitoring your route with background location updates.',
      );
      await refreshRuntimeState();
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setMessage(
        `Unable to start monitoring: ${detail}. Check that the API is running at ${API_BASE_URL}.`,
      );
    } finally {
      setBusy(false);
    }
  }, [busy, refreshRuntimeState, snapshot.active]);

  const handleStopTrip = useCallback(async () => {
    if (busy || !snapshot.active) {
      return;
    }

    setBusy(true);
    const tripToComplete = snapshot.tripId ?? activeTripId;
    try {
      if (tripToComplete) {
        try {
          await fetch(`${API_BASE_URL}/api/trips/${tripToComplete}/complete`, {
            method: 'POST',
          });
        } catch {
          // Stopping local monitoring must still succeed if the backend is unreachable.
        }
      }
      await stopTripTracking();
      setActiveTripId(null);
      setMessage('Trip ended. Background location monitoring stopped.');
      await refreshRuntimeState();
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setMessage(`Unable to stop monitoring cleanly: ${detail}`);
    } finally {
      setBusy(false);
    }
  }, [activeTripId, busy, refreshRuntimeState, snapshot.active, snapshot.tripId]);

  const isTracking = snapshot.active;
  const gpsModeLabel = getModeLabel(snapshot.mode);
  const currentTripId = snapshot.tripId ?? activeTripId;
  const hasBothPermissions =
    permissions.foreground === 'granted' && permissions.background === 'granted';

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <LocationDisclosureModal
        visible={disclosureVisible}
        onComplete={(result) => {
          void handleDisclosureComplete(result);
        }}
      />

      <ScrollView contentContainerStyle={styles.container}>
        <View style={styles.header}>
          <View style={styles.brandRow}>
            <View style={styles.logo}>
              <Text style={styles.logoText}>W</Text>
            </View>
            <View>
              <Text style={styles.brandTitle}>Wayora AI</Text>
              <Text style={styles.brandSubtitle}>Mobile Safety Monitor</Text>
            </View>
          </View>
          <View
            style={[
              styles.tripBadge,
              isTracking ? styles.tripBadgeActive : styles.tripBadgeIdle,
            ]}
          >
            <View
              style={[
                styles.statusDot,
                { backgroundColor: isTracking ? '#2DD4BF' : '#64748B' },
              ]}
            />
            <Text style={styles.tripBadgeText}>{isTracking ? 'Monitoring' : 'Idle'}</Text>
          </View>
        </View>

        <View style={styles.messageBox}>
          <Text style={styles.messageText}>{message}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardLabel}>ACTIVE API SERVER</Text>
          <Text style={styles.apiUrl} selectable>
            {API_BASE_URL}
          </Text>
          <Text style={styles.helper}>
            Default Android emulator host is 10.0.2.2:8000. Set EXPO_PUBLIC_API_URL in
            mobile/.env for a physical device or deployed backend.
          </Text>
        </View>

        <View style={styles.card}>
          <View style={styles.cardHeader}>
            <Text style={styles.cardTitle}>Trip monitor</Text>
            <View style={[styles.modePill, snapshot.mode === 'high_precision' && styles.modePillHigh]}>
              <Text
                style={[
                  styles.modePillText,
                  snapshot.mode === 'high_precision' && styles.modePillTextHigh,
                ]}
              >
                {gpsModeLabel}
              </Text>
            </View>
          </View>

          <Text style={styles.modeHeadline}>{gpsModeLabel}</Text>
          <Text style={styles.helper}>
            {isTracking
              ? 'Android foreground service is active. Validated GPS points stream to the FastAPI backend with drift filtering.'
              : 'Start a trip to launch the foreground service, persistent safety notification, and adaptive GPS engine.'}
          </Text>

          <View style={styles.statsGrid}>
            <View style={styles.statBox}>
              <Text style={styles.statLabel}>Points sent</Text>
              <Text style={styles.statValue}>{snapshot.validatedPoints}</Text>
            </View>
            <View style={styles.statBox}>
              <Text style={styles.statLabel}>Filtered drift/noise</Text>
              <Text style={styles.statValue}>{snapshot.discardedPoints}</Text>
            </View>
            <View style={styles.statBox}>
              <Text style={styles.statLabel}>Last accuracy</Text>
              <Text style={styles.statValue}>
                {snapshot.lastAccuracy !== null
                  ? `±${snapshot.lastAccuracy.toFixed(1)} m`
                  : '—'}
              </Text>
            </View>
            <View style={styles.statBox}>
              <Text style={styles.statLabel}>Risk level</Text>
              <Text style={styles.statValue}>
                {snapshot.lastRiskLevel
                  ? `${snapshot.lastRiskLevel.toUpperCase()}${
                      snapshot.lastRiskScore !== null
                        ? ` (${snapshot.lastRiskScore}/100)`
                        : ''
                    }`
                  : '—'}
              </Text>
            </View>
          </View>

          <View style={styles.detailRows}>
            <Text style={styles.detailText}>
              Trip ID: {currentTripId ? currentTripId.slice(0, 12) + '…' : 'Not started'}
            </Text>
            <Text style={styles.detailText}>
              Last fix:{' '}
              {snapshot.lastLat !== null && snapshot.lastLng !== null
                ? `${snapshot.lastLat.toFixed(5)}, ${snapshot.lastLng.toFixed(5)}`
                : 'Waiting for validated GPS fix'}
            </Text>
            <Text style={styles.detailText}>
              Corridor deviation:{' '}
              {snapshot.lastDeviationM !== null
                ? `${snapshot.lastDeviationM.toFixed(1)} m`
                : '—'}
            </Text>
            {snapshot.lastUploadError ? (
              <Text style={styles.errorText}>Last upload issue: {snapshot.lastUploadError}</Text>
            ) : null}
          </View>

          <View style={styles.buttonRow}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Start trip monitoring"
              testID="start-trip-button"
              disabled={busy || isTracking}
              onPress={() => {
                void handleStartTrip();
              }}
              style={({ pressed }) => [
                styles.primaryButton,
                (busy || isTracking) && styles.buttonDisabled,
                pressed && styles.buttonPressed,
              ]}
            >
              {busy && !isTracking ? (
                <ActivityIndicator color="#04202A" />
              ) : (
                <Text style={styles.primaryButtonText}>Start Trip</Text>
              )}
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Stop trip monitoring"
              testID="stop-trip-button"
              disabled={busy || !isTracking}
              onPress={() => {
                void handleStopTrip();
              }}
              style={({ pressed }) => [
                styles.dangerButton,
                (busy || !isTracking) && styles.buttonDisabled,
                pressed && styles.buttonPressed,
              ]}
            >
              <Text style={styles.dangerButtonText}>Stop Trip</Text>
            </Pressable>
          </View>
        </View>

        <View style={styles.card}>
          <View style={styles.cardHeader}>
            <Text style={styles.cardTitle}>Location permissions</Text>
            <View
              style={[
                styles.permissionSummary,
                hasBothPermissions ? styles.permissionSummaryOk : styles.permissionSummaryWarn,
              ]}
            >
              <Text
                style={[
                  styles.permissionSummaryText,
                  hasBothPermissions
                    ? styles.permissionGranted
                    : styles.permissionPending,
                ]}
              >
                {hasBothPermissions ? 'Ready' : 'Action needed'}
              </Text>
            </View>
          </View>

          <PermissionRow label="Foreground location" status={permissions.foreground} />
          <PermissionRow label="Background location" status={permissions.background} />

          <Text style={styles.helper}>
            Background access is required for the Android foreground service notification:
            “{FOREGROUND_NOTIFICATION_TITLE}” — “{FOREGROUND_NOTIFICATION_BODY}”.
          </Text>

          <View style={styles.linkRow}>
            <Pressable
              accessibilityRole="button"
              testID="review-disclosure-button"
              onPress={() => setDisclosureVisible(true)}
              style={({ pressed }) => [styles.secondaryButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.secondaryButtonText}>Review Prominent Disclosure</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              onPress={() => {
                void Linking.openSettings();
              }}
              style={({ pressed }) => [styles.ghostButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.ghostButtonText}>Open Settings</Text>
            </Pressable>
          </View>
        </View>

        <View style={styles.disclaimerBox}>
          <Text style={styles.disclaimerTitle}>Safety reminder</Text>
          <Text style={styles.disclaimerText}>
            Route deviations can happen because of traffic, road closures, or diversions. A Wayora
            AI alert is not proof of a scam, and nearby police listings are a directory lookup —
            not direct emergency dispatch. Call your local emergency number directly if you are in
            danger.
          </Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#06141D',
    paddingTop: Platform.OS === 'android' ? 30 : 0,
  },
  container: {
    paddingHorizontal: 18,
    paddingTop: 16,
    paddingBottom: 36,
    gap: 14,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 4,
  },
  brandRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 11,
  },
  logo: {
    width: 42,
    height: 42,
    borderRadius: 13,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
  },
  logoText: {
    color: '#04202A',
    fontSize: 22,
    fontWeight: '900',
  },
  brandTitle: {
    color: '#F1FBFF',
    fontSize: 21,
    fontWeight: '800',
  },
  brandSubtitle: {
    color: '#8FA9B5',
    fontSize: 12,
    marginTop: 1,
  },
  tripBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: 999,
    borderWidth: 1,
    paddingHorizontal: 11,
    paddingVertical: 7,
    gap: 7,
  },
  tripBadgeActive: {
    backgroundColor: '#0B2F2C',
    borderColor: '#1E6B62',
  },
  tripBadgeIdle: {
    backgroundColor: '#0E2230',
    borderColor: '#244453',
  },
  tripBadgeText: {
    color: '#D8F3EE',
    fontSize: 12,
    fontWeight: '700',
  },
  statusDot: {
    width: 9,
    height: 9,
    borderRadius: 999,
  },
  messageBox: {
    borderRadius: 13,
    borderWidth: 1,
    borderColor: '#1C4656',
    backgroundColor: '#0B2432',
    paddingHorizontal: 14,
    paddingVertical: 12,
  },
  messageText: {
    color: '#CBE8F2',
    fontSize: 13,
    lineHeight: 19,
  },
  card: {
    borderRadius: 18,
    borderWidth: 1,
    borderColor: '#183745',
    backgroundColor: '#0B1F2B',
    padding: 16,
    gap: 10,
  },
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
  },
  cardTitle: {
    color: '#F1FBFF',
    fontSize: 17,
    fontWeight: '800',
  },
  cardLabel: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.1,
  },
  apiUrl: {
    color: '#F8FDFF',
    fontSize: 18,
    fontWeight: '700',
  },
  helper: {
    color: '#8FA9B5',
    fontSize: 12.5,
    lineHeight: 18,
  },
  modePill: {
    borderRadius: 999,
    backgroundColor: '#0E3030',
    borderWidth: 1,
    borderColor: '#1F6B64',
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  modePillHigh: {
    backgroundColor: '#3A1F0B',
    borderColor: '#9A5B1A',
  },
  modePillText: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
  },
  modePillTextHigh: {
    color: '#FDBA74',
  },
  modeHeadline: {
    color: '#F8FDFF',
    fontSize: 20,
    fontWeight: '800',
  },
  statsGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 9,
    marginTop: 4,
  },
  statBox: {
    width: '48%',
    borderRadius: 12,
    backgroundColor: '#081824',
    borderWidth: 1,
    borderColor: '#143242',
    padding: 11,
  },
  statLabel: {
    color: '#7F9AA7',
    fontSize: 11,
    marginBottom: 4,
  },
  statValue: {
    color: '#E9FAF7',
    fontSize: 15,
    fontWeight: '800',
  },
  detailRows: {
    gap: 4,
    marginTop: 2,
  },
  detailText: {
    color: '#9FB9C5',
    fontSize: 12,
    lineHeight: 18,
  },
  errorText: {
    color: '#FCA5A5',
    fontSize: 12,
    lineHeight: 18,
    marginTop: 4,
  },
  buttonRow: {
    flexDirection: 'row',
    gap: 10,
    marginTop: 6,
  },
  primaryButton: {
    flex: 1,
    minHeight: 50,
    borderRadius: 13,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  primaryButtonText: {
    color: '#04202A',
    fontSize: 15,
    fontWeight: '800',
  },
  dangerButton: {
    flex: 1,
    minHeight: 50,
    borderRadius: 13,
    backgroundColor: '#3B141A',
    borderWidth: 1,
    borderColor: '#7F1D2D',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  dangerButtonText: {
    color: '#FDA4AF',
    fontSize: 15,
    fontWeight: '800',
  },
  buttonDisabled: {
    opacity: 0.45,
  },
  buttonPressed: {
    opacity: 0.8,
  },
  permissionSummary: {
    borderRadius: 999,
    borderWidth: 1,
    paddingHorizontal: 9,
    paddingVertical: 4,
  },
  permissionSummaryOk: {
    backgroundColor: '#0B2F2C',
    borderColor: '#1E6B62',
  },
  permissionSummaryWarn: {
    backgroundColor: '#352410',
    borderColor: '#8A5B16',
  },
  permissionSummaryText: {
    fontSize: 11,
    fontWeight: '800',
  },
  permissionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    borderRadius: 11,
    backgroundColor: '#081824',
    borderWidth: 1,
    borderColor: '#143242',
    paddingHorizontal: 12,
    paddingVertical: 11,
  },
  permissionLabel: {
    flex: 1,
    color: '#D6EAF2',
    fontSize: 13,
    fontWeight: '600',
  },
  permissionValue: {
    fontSize: 12,
    fontWeight: '800',
  },
  permissionGranted: {
    color: '#5EEAD4',
  },
  permissionPending: {
    color: '#FBBF24',
  },
  linkRow: {
    flexDirection: 'row',
    gap: 9,
    marginTop: 4,
  },
  secondaryButton: {
    flex: 1,
    minHeight: 44,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
  },
  secondaryButtonText: {
    color: '#A5F3FC',
    fontSize: 12.5,
    fontWeight: '800',
    textAlign: 'center',
  },
  ghostButton: {
    minHeight: 44,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#244453',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  ghostButtonText: {
    color: '#C7DCE5',
    fontSize: 12.5,
    fontWeight: '700',
  },
  disclaimerBox: {
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#3A2A16',
    backgroundColor: '#1B160D',
    padding: 14,
    gap: 6,
  },
  disclaimerTitle: {
    color: '#FCD9A5',
    fontSize: 13,
    fontWeight: '800',
  },
  disclaimerText: {
    color: '#C7B28E',
    fontSize: 12,
    lineHeight: 18,
  },
});
