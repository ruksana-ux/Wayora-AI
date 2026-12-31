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
  TextInput,
  View,
} from 'react-native';
import CodePhraseCard from './src/components/CodePhraseCard';
import LocationDisclosureModal, {
  getLocationConsent,
} from './src/components/LocationDisclosureModal';
import type { DisclosureResult } from './src/components/LocationDisclosureModal';
import PlateScannerModal from './src/components/PlateScannerModal';
import PrivacyDataSafetyModal from './src/components/PrivacyDataSafetyModal';
import SafeHavenFareCard from './src/components/SafeHavenFareCard';
import {
  formatAudioBlackboxLabel,
  getAudioBlackboxSnapshot,
  stopAudioBlackbox,
  subscribeToAudioBlackbox,
  syncAudioBlackboxForRisk,
} from './src/services/audioBlackbox';
import type { AudioBlackboxSnapshot } from './src/services/audioBlackbox';
import { stopVoiceCodePhraseListener } from './src/services/voiceCodePhrase';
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
import {
  formatPushStatusLabel,
  getLastPushAlert,
  getPushNotificationStatus,
  initializePushNotifications,
  retryPushRegistration,
} from './src/services/pushNotifications';
import type {
  IncomingPushAlert,
  PushRegistrationState,
} from './src/services/pushNotifications';
import {
  getEmergencySettings,
  getLastKnownNetworkState,
  getOfflineFallbackSummary,
  initializeOfflineFallbackMonitor,
  parseTrustedContacts,
  saveEmergencySettings,
  simulateOfflineOffRouteTest,
  subscribeToNetworkState,
  syncOfflineFallbackQueue,
} from './src/services/offlineSmsFallback';
import type {
  NetworkSnapshot,
  OfflineFallbackSummary,
} from './src/services/offlineSmsFallback';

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
  const [privacyVisible, setPrivacyVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [activeTripId, setActiveTripId] = useState<string | null>(null);
  const [tripOrigin, setTripOrigin] = useState<{ lat: number; lng: number } | null>(null);
  const [message, setMessage] = useState(
    'Accept the location disclosure to enable background trip monitoring.',
  );
  const [pushStatus, setPushStatus] = useState<PushRegistrationState>(() =>
    getPushNotificationStatus(),
  );
  const [lastPushAlert, setLastPushAlert] = useState<IncomingPushAlert | null>(() =>
    getLastPushAlert(),
  );
  const [network, setNetwork] = useState<NetworkSnapshot>(() =>
    getLastKnownNetworkState(),
  );
  const [vehicleRegistration, setVehicleRegistration] = useState('');
  const [plateScannerVisible, setPlateScannerVisible] = useState(false);
  const [vehiclePlate, setVehiclePlate] = useState<string | null>(null);
  const [pendingVehiclePlate, setPendingVehiclePlate] = useState<string | null>(null);
  const [audioSnapshot, setAudioSnapshot] = useState<AudioBlackboxSnapshot>(() =>
    getAudioBlackboxSnapshot(),
  );
  const [contactsInput, setContactsInput] = useState('');
  const [emergencySummary, setEmergencySummary] = useState<OfflineFallbackSummary>({
    pendingCount: 0,
    totalEvents: 0,
    lastEvent: null,
  });
  const [simTestBusy, setSimTestBusy] = useState(false);
  const [emergencyMessage, setEmergencyMessage] = useState(
    'Configure trusted contacts to enable offline SIM SMS fallback.',
  );

  const refreshRuntimeState = useCallback(async () => {
    try {
      const [nextSnapshot, foreground, background, fallbackSummary] = await Promise.all([
        getTrackingSnapshot(),
        Location.getForegroundPermissionsAsync(),
        Location.getBackgroundPermissionsAsync(),
        getOfflineFallbackSummary(),
      ]);
      setSnapshot(nextSnapshot);
      setPermissions({
        foreground: normalizePermission(foreground.status),
        background: normalizePermission(background.status),
      });
      setPushStatus(getPushNotificationStatus());
      setLastPushAlert(getLastPushAlert());
      setEmergencySummary(fallbackSummary);
      if (nextSnapshot.active) {
        await syncAdaptivePolling();
      }
      const nextAudioSnapshot = await syncAudioBlackboxForRisk(
        nextSnapshot.tripId,
        nextSnapshot.lastRiskLevel,
      );
      setAudioSnapshot(nextAudioSnapshot);
    } catch {
      // Keep the last known state if a refresh fails transiently.
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    let unsubscribeNetwork: (() => void) | null = null;
    let unsubscribeAudio: (() => void) | null = null;

    const bootstrap = async () => {
      const consent = await getLocationConsent();
      if (mounted) {
        setDisclosureVisible(consent?.status !== 'accepted');
      }
      await refreshRuntimeState();

      try {
        const [initialNetwork, settings, summary] = await Promise.all([
          initializeOfflineFallbackMonitor(async () => {
            const snap = await getTrackingSnapshot();
            return {
              active: snap.active,
              tripId: snap.tripId,
              lat: snap.lastLat,
              lng: snap.lastLng,
              riskLevel: snap.lastRiskLevel,
              riskScore: snap.lastRiskScore,
              lastValidatedAt: snap.lastValidatedAt,
            };
          }),
          getEmergencySettings(),
          getOfflineFallbackSummary(),
        ]);
        if (mounted) {
          setNetwork(initialNetwork);
          setVehicleRegistration(settings.vehicleRegistration);
          setContactsInput(settings.contacts.join(', '));
          setEmergencySummary(summary);
        }
      } catch {
        // Keep local defaults if emergency settings cannot be loaded.
      }

      if (!mounted) {
        return;
      }

      unsubscribeAudio = subscribeToAudioBlackbox((nextAudioSnapshot) => {
        if (mounted) {
          setAudioSnapshot(nextAudioSnapshot);
        }
      });

      unsubscribeNetwork = subscribeToNetworkState((nextNetwork) => {
        if (!mounted) {
          return;
        }
        setNetwork(nextNetwork);
        void getOfflineFallbackSummary()
          .then((summary) => {
            if (mounted) {
              setEmergencySummary(summary);
            }
          })
          .catch(() => undefined);
        if (
          nextNetwork.isConnected === true &&
          getPushNotificationStatus().status === 'registration_failed'
        ) {
          void retryPushRegistration().then((nextStatus) => {
            if (mounted) {
              setPushStatus(nextStatus);
            }
          });
        }
      });

      void initializePushNotifications().then((nextStatus) => {
        if (mounted) {
          setPushStatus(nextStatus);
        }
      });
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
      unsubscribeNetwork?.();
      unsubscribeAudio?.();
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
      setTripOrigin(endpoints.origin);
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
      setVehiclePlate(null);
      let startMessage =
        'Trip active. Wayora AI is monitoring your route with background location updates.';
      if (pendingVehiclePlate) {
        try {
          const bindResponse = await fetch(
            `${API_BASE_URL}/api/trips/${trip.trip_id}/vehicle-plate`,
            {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ plate: pendingVehiclePlate }),
            },
          );
          if (bindResponse.ok) {
            const bindBody = (await bindResponse.json()) as {
              normalized_plate?: string;
              vehicle_plate?: string;
            };
            const boundPlate =
              bindBody.normalized_plate ?? bindBody.vehicle_plate ?? pendingVehiclePlate;
            setVehiclePlate(boundPlate);
            setPendingVehiclePlate(null);
            startMessage = `Trip active. Vehicle ${boundPlate} bound to this trip. Wayora AI is monitoring your route.`;
          } else {
            startMessage = `Trip active. Pending plate ${pendingVehiclePlate} could not be bound automatically; scan again during the trip.`;
          }
        } catch {
          startMessage = `Trip active. Pending plate ${pendingVehiclePlate} could not be bound; scan again during the trip.`;
        }
      }
      setMessage(startMessage);
      await refreshRuntimeState();
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setMessage(
        `Unable to start monitoring: ${detail}. Check that the API is running at ${API_BASE_URL}.`,
      );
    } finally {
      setBusy(false);
    }
  }, [busy, pendingVehiclePlate, refreshRuntimeState, snapshot.active]);

  const handleStopTrip = useCallback(async () => {
    if (busy || !snapshot.active) {
      return;
    }

    setBusy(true);
    const tripToComplete = snapshot.tripId ?? activeTripId;
    try {
      // Stop the voice listener and microphone loop first, then clear local tracking
      // state before the best-effort backend completion call so the 1s refresh cannot
      // restart listening or recording.
      await stopVoiceCodePhraseListener();
      const stoppedAudio = await stopAudioBlackbox();
      setAudioSnapshot(stoppedAudio);
      await stopTripTracking();
      setActiveTripId(null);
      setTripOrigin(null);
      setVehiclePlate(null);
      setPendingVehiclePlate(null);
      if (tripToComplete) {
        try {
          await fetch(`${API_BASE_URL}/api/trips/${tripToComplete}/complete`, {
            method: 'POST',
          });
        } catch {
          // Stopping local monitoring must still succeed if the backend is unreachable.
        }
      }
      setMessage('Trip ended. Background location monitoring stopped.');
      await refreshRuntimeState();
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setMessage(`Unable to stop monitoring cleanly: ${detail}`);
    } finally {
      setBusy(false);
    }
  }, [activeTripId, busy, refreshRuntimeState, snapshot.active, snapshot.tripId]);

  const handlePlateVerified = useCallback((plate: string, boundToTrip: boolean) => {
    if (boundToTrip) {
      setVehiclePlate(plate);
      setPendingVehiclePlate(null);
      setMessage(`Vehicle plate ${plate} verified and bound to the active trip.`);
    } else {
      setPendingVehiclePlate(plate);
      setMessage(
        `Vehicle plate ${plate} verified. It will bind automatically when you start a trip.`,
      );
    }
  }, []);

  const handleSaveEmergencySettings = useCallback(async () => {
    try {
      const saved = await saveEmergencySettings({
        vehicleRegistration,
        contacts: parseTrustedContacts(contactsInput),
      });
      setVehicleRegistration(saved.vehicleRegistration);
      setContactsInput(saved.contacts.join(', '));
      setEmergencyMessage(
        saved.contacts.length > 0
          ? `Saved emergency settings with ${saved.contacts.length} trusted contact(s).`
          : 'Saved vehicle registration. Add trusted contacts to enable offline SMS fallback.',
      );
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setEmergencyMessage(`Unable to save emergency settings: ${detail}`);
    }
  }, [contactsInput, vehicleRegistration]);

  const handleRetryPushRegistration = useCallback(async () => {
    const nextStatus = await retryPushRegistration();
    setPushStatus(nextStatus);
    setEmergencyMessage(`Push status: ${formatPushStatusLabel(nextStatus.status)}.`);
  }, []);

  const handleSimulateOfflineTest = useCallback(async () => {
    if (simTestBusy) {
      return;
    }
    setSimTestBusy(true);
    setEmergencyMessage('Preparing compressed offline emergency SMS payload...');
    try {
      const saved = await saveEmergencySettings({
        vehicleRegistration,
        contacts: parseTrustedContacts(contactsInput),
      });
      setVehicleRegistration(saved.vehicleRegistration);
      setContactsInput(saved.contacts.join(', '));

      const snap = await getTrackingSnapshot();
      const hasLiveFix =
        snap.active &&
        typeof snap.lastLat === 'number' &&
        Number.isFinite(snap.lastLat) &&
        typeof snap.lastLng === 'number' &&
        Number.isFinite(snap.lastLng);
      const event = await simulateOfflineOffRouteTest({
        tripId: hasLiveFix ? snap.tripId : null,
        lat: hasLiveFix ? snap.lastLat : null,
        lng: hasLiveFix ? snap.lastLng : null,
        riskScore: hasLiveFix ? snap.lastRiskScore : null,
      });
      setEmergencySummary(await getOfflineFallbackSummary());
      const smsLabel = event.sms_status.replace(/_/g, ' ');
      setEmergencyMessage(
        `Offline fallback test ${smsLabel} for trip ${event.trip_id}. ${
          event.sms_result ?? 'Payload queued locally.'
        }`,
      );

      if (getLastKnownNetworkState().isConnected === true) {
        try {
          await syncOfflineFallbackQueue();
          setEmergencySummary(await getOfflineFallbackSummary());
        } catch {
          // Keep the persistent local queue if sync is unavailable.
        }
      }
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unknown error';
      setEmergencyMessage(`Offline fallback test failed: ${detail}`);
    } finally {
      setSimTestBusy(false);
    }
  }, [contactsInput, simTestBusy, vehicleRegistration]);

  const handleCall112 = useCallback(async () => {
    try {
      await Linking.openURL('tel:112');
    } catch {
      setMessage(
        'Unable to open the phone dialer automatically. Call 112 directly from your phone in an emergency.',
      );
    }
  }, []);

  const isTracking = snapshot.active;
  const gpsModeLabel = getModeLabel(snapshot.mode);
  const currentTripId = snapshot.tripId ?? activeTripId;
  const hasBothPermissions =
    permissions.foreground === 'granted' && permissions.background === 'granted';
  const isOffline = network.isConnected === false;
  const networkLabel = isOffline ? 'Offline — SIM SMS Fallback Ready' : 'Online';
  const pushStatusLabel = formatPushStatusLabel(pushStatus.status);
  const lastFallbackEvent = emergencySummary.lastEvent;
  const safeHavenLatitude = snapshot.lastLat ?? tripOrigin?.lat ?? null;
  const safeHavenLongitude = snapshot.lastLng ?? tripOrigin?.lng ?? null;
  const vehicleBadgeLabel = vehiclePlate
    ? `Vehicle Bound: ${vehiclePlate}`
    : pendingVehiclePlate
      ? `Vehicle Bound: Pending ${pendingVehiclePlate}`
      : 'Vehicle Bound: Not bound';
  const audioBadgeLabel = formatAudioBlackboxLabel(audioSnapshot);

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <LocationDisclosureModal
        visible={disclosureVisible}
        onComplete={(result) => {
          void handleDisclosureComplete(result);
        }}
      />
      <PrivacyDataSafetyModal
        visible={privacyVisible}
        onClose={() => setPrivacyVisible(false)}
        apiBaseUrl={API_BASE_URL}
      />
      <PlateScannerModal
        visible={plateScannerVisible}
        onClose={() => setPlateScannerVisible(false)}
        apiBaseUrl={API_BASE_URL}
        tripId={currentTripId}
        onPlateVerified={handlePlateVerified}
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

        <View style={styles.badgeRow}>
          <View
            style={[
              styles.evidenceBadge,
              (vehiclePlate || pendingVehiclePlate) && styles.evidenceBadgeActive,
            ]}
          >
            <Text style={styles.evidenceBadgeText}>{vehicleBadgeLabel}</Text>
          </View>
          <View
            style={[
              styles.evidenceBadge,
              audioSnapshot.active && styles.evidenceBadgeRecording,
            ]}
          >
            <Text style={styles.evidenceBadgeText}>{audioBadgeLabel}</Text>
          </View>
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

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Call 112 Emergency"
            testID="call-112-emergency-button"
            onPress={() => {
              void handleCall112();
            }}
            style={({ pressed }) => [styles.emergencyButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.emergencyButtonText}>Call 112 Emergency</Text>
          </Pressable>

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
            <Text style={styles.cardTitle}>Vehicle Plate &amp; Audio Blackbox</Text>
            <View style={[styles.modePill, audioSnapshot.active && styles.modePillHigh]}>
              <Text
                style={[
                  styles.modePillText,
                  audioSnapshot.active && styles.modePillTextHigh,
                ]}
              >
                {audioSnapshot.active ? 'Recording' : 'Standby'}
              </Text>
            </View>
          </View>
          <Text style={styles.helper}>
            Scan the vehicle number plate before boarding or during an active trip. Encrypted
            15-second ambient audio chunks record only during Level-2/Level-3 risk alerts and
            expire automatically after 7 days.
          </Text>
          <View style={styles.detailRows}>
            <Text style={styles.detailText}>
              Vehicle plate:{' '}
              {vehiclePlate
                ? vehiclePlate
                : pendingVehiclePlate
                  ? `${pendingVehiclePlate} (binds on trip start)`
                  : 'Not bound'}
            </Text>
            <Text style={styles.detailText}>
              Audio blackbox: {audioSnapshot.active ? 'Recording 15s Chunk' : 'Standby'}
            </Text>
            <Text style={styles.detailText}>
              Encrypted chunks uploaded: {audioSnapshot.uploadedChunks}
            </Text>
            {audioSnapshot.lastUploadedChunkId ? (
              <Text style={styles.detailText}>
                Last chunk: {audioSnapshot.lastUploadedChunkId.slice(0, 18)}...
              </Text>
            ) : null}
            {audioSnapshot.lastChecksum ? (
              <Text style={styles.detailText}>
                SHA-256: {audioSnapshot.lastChecksum.slice(0, 24)}...
              </Text>
            ) : null}
            {audioSnapshot.lastError ? (
              <Text style={styles.errorText}>{audioSnapshot.lastError}</Text>
            ) : null}
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Scan vehicle plate"
            testID="open-plate-scanner-button"
            onPress={() => setPlateScannerVisible(true)}
            style={({ pressed }) => [styles.saveButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.saveButtonText}>Scan Vehicle Plate</Text>
          </Pressable>
        </View>

        <CodePhraseCard
          apiBaseUrl={API_BASE_URL}
          tripId={currentTripId}
          isTracking={isTracking}
          latitude={snapshot.lastLat}
          longitude={snapshot.lastLng}
        />

        {isTracking && currentTripId ? (
          <SafeHavenFareCard
            apiBaseUrl={API_BASE_URL}
            tripId={currentTripId}
            latitude={safeHavenLatitude}
            longitude={safeHavenLongitude}
          />
        ) : null}

        <View style={styles.card}>
          <View style={styles.cardHeader}>
            <Text style={styles.cardTitle}>Offline &amp; Emergency Fallback Status</Text>
            <View
              style={[
                styles.networkPill,
                isOffline ? styles.networkPillOffline : styles.networkPillOnline,
              ]}
            >
              <Text
                style={[
                  styles.networkPillText,
                  isOffline ? styles.networkPillTextOffline : styles.networkPillTextOnline,
                ]}
              >
                {networkLabel}
              </Text>
            </View>
          </View>

          <View style={styles.detailRows}>
            <Text style={styles.detailText}>
              Network:{' '}
              {isOffline
                ? 'Offline - persistent SIM SMS fallback queue is active'
                : 'Online - fallback queue syncs to FastAPI'}
            </Text>
            <Text style={styles.detailText}>Push registration: {pushStatusLabel}</Text>
            {pushStatus.tokenPreview ? (
              <Text style={styles.detailText}>Device token: {pushStatus.tokenPreview}</Text>
            ) : null}
          </View>
          <Text style={styles.helper}>{pushStatus.detail}</Text>

          {pushStatus.status === 'registration_failed' ? (
            <Pressable
              accessibilityRole="button"
              testID="retry-push-registration-button"
              onPress={() => {
                void handleRetryPushRegistration();
              }}
              style={({ pressed }) => [styles.saveButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.saveButtonText}>Retry Push Registration</Text>
            </Pressable>
          ) : null}

          <View style={styles.inputGroup}>
            <Text style={styles.inputLabel}>Vehicle registration (optional)</Text>
            <TextInput
              value={vehicleRegistration}
              onChangeText={setVehicleRegistration}
              placeholder="e.g. KA01AB1234"
              placeholderTextColor="#5E7A87"
              autoCapitalize="characters"
              autoCorrect={false}
              style={styles.textInput}
            />
          </View>

          <View style={styles.inputGroup}>
            <Text style={styles.inputLabel}>Trusted contacts for offline SMS (comma-separated)</Text>
            <TextInput
              value={contactsInput}
              onChangeText={setContactsInput}
              placeholder="+919876543210, +911234567890"
              placeholderTextColor="#5E7A87"
              keyboardType="phone-pad"
              autoCorrect={false}
              multiline
              style={[styles.textInput, styles.textInputMultiline]}
            />
          </View>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Save emergency SMS settings"
            testID="save-emergency-settings-button"
            onPress={() => {
              void handleSaveEmergencySettings();
            }}
            style={({ pressed }) => [styles.saveButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.saveButtonText}>Save Emergency Settings</Text>
          </Pressable>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Simulate Offline Off-Route Test"
            testID="simulate-offline-offroute-test"
            disabled={simTestBusy}
            onPress={() => {
              void handleSimulateOfflineTest();
            }}
            style={({ pressed }) => [
              styles.simulateButton,
              simTestBusy && styles.buttonDisabled,
              pressed && styles.buttonPressed,
            ]}
          >
            {simTestBusy ? (
              <ActivityIndicator color="#FDBA74" />
            ) : (
              <Text style={styles.simulateButtonText}>Simulate Offline Off-Route Test</Text>
            )}
          </Pressable>

          <Text style={styles.helper}>{emergencyMessage}</Text>

          <View style={styles.fallbackDetailBox}>
            <Text style={styles.fallbackEventHeader}>
              Persistent fallback queue: {emergencySummary.pendingCount} pending |{' '}
              {emergencySummary.totalEvents} logged locally
            </Text>
            {lastFallbackEvent ? (
              <>
                <Text style={styles.fallbackEventHeader}>
                  {lastFallbackEvent.simulated ? 'Last simulated offline test' : 'Last fallback event'}:{' '}
                  {lastFallbackEvent.sms_status.replace(/_/g, ' ')} |{' '}
                  {lastFallbackEvent.risk_level.toUpperCase()} (Level-
                  {lastFallbackEvent.risk_level === 'high' ? 3 : 2}) |{' '}
                  {lastFallbackEvent.synced ? 'Synced to backend' : 'Pending backend sync'}
                </Text>
                <Text style={styles.fallbackEventPayload} selectable>
                  {lastFallbackEvent.message}
                </Text>
                {lastFallbackEvent.sms_result ? (
                  <Text style={styles.helper}>{lastFallbackEvent.sms_result}</Text>
                ) : null}
              </>
            ) : (
              <Text style={styles.helper}>
                No offline fallback events yet. Run the simulator test to preview the compact SMS
                payload without disabling PC internet.
              </Text>
            )}
          </View>

          {lastPushAlert ? (
            <View style={styles.pushAlertBox}>
              <Text style={styles.pushAlertTitle}>Last push alert: {lastPushAlert.title}</Text>
              <Text style={styles.pushAlertBody}>{lastPushAlert.body}</Text>
            </View>
          ) : null}

          <Text style={styles.helper}>
            Offline SIM SMS fallback queues a compact emergency SMS with trip ID, verified lat/lng,
            a Google Maps pin link, vehicle registration, and risk level. It activates when the
            device is offline or backend uploads fail during a Level-2/3 risk state. SMS is handed
            to the device messaging app; delivery is not verified by Wayora AI, and no internet
            connection is disabled by the simulator test.
          </Text>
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

        <View style={styles.card}>
          <View style={styles.cardHeader}>
            <Text style={styles.cardTitle}>Privacy &amp; Data Safety</Text>
          </View>
          <Text style={styles.helper}>
            GPS breadcrumbs and trusted contact numbers are encrypted in transit (HTTPS/WSS), kept
            within defined retention limits, and can be permanently deleted on request. During
            Level-2/Level-3 risk alerts, 15-second ambient audio chunks are encrypted at rest,
            expire after 7 days, and are permanently deleted with your trip data. The Discreet
            Voice Guard matches your code phrase on-device and never records or stores speech
            transcripts.
          </Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Open Privacy and Data Safety"
            testID="open-privacy-data-safety-button"
            onPress={() => setPrivacyVisible(true)}
            style={({ pressed }) => [styles.saveButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.saveButtonText}>Privacy &amp; Data Safety</Text>
          </Pressable>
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
  badgeRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  evidenceBadge: {
    borderRadius: 999,
    borderWidth: 1,
    borderColor: '#244453',
    backgroundColor: '#0E2230',
    paddingHorizontal: 11,
    paddingVertical: 6,
  },
  evidenceBadgeActive: {
    borderColor: '#1E6B62',
    backgroundColor: '#0B2F2C',
  },
  evidenceBadgeRecording: {
    borderColor: '#9A5B1A',
    backgroundColor: '#3A1F0B',
  },
  evidenceBadgeText: {
    color: '#D8F3EE',
    fontSize: 11.5,
    fontWeight: '800',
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
  networkPill: {
    borderRadius: 999,
    borderWidth: 1,
    paddingHorizontal: 9,
    paddingVertical: 4,
    maxWidth: '58%',
  },
  networkPillOnline: {
    backgroundColor: '#0B2F2C',
    borderColor: '#1E6B62',
  },
  networkPillOffline: {
    backgroundColor: '#3B141A',
    borderColor: '#7F1D2D',
  },
  networkPillText: {
    fontSize: 10.5,
    fontWeight: '800',
  },
  networkPillTextOnline: {
    color: '#5EEAD4',
  },
  networkPillTextOffline: {
    color: '#FDA4AF',
  },
  inputGroup: {
    gap: 5,
    marginTop: 2,
  },
  inputLabel: {
    color: '#B9D6E2',
    fontSize: 12,
    fontWeight: '700',
  },
  textInput: {
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#1E4454',
    backgroundColor: '#081824',
    color: '#F1FBFF',
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 13,
  },
  textInputMultiline: {
    minHeight: 64,
    textAlignVertical: 'top',
  },
  saveButton: {
    minHeight: 42,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  saveButtonText: {
    color: '#A5F3FC',
    fontSize: 13,
    fontWeight: '800',
  },
  simulateButton: {
    minHeight: 50,
    borderRadius: 13,
    borderWidth: 1,
    borderColor: '#9A5B1A',
    backgroundColor: '#3A1F0B',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
    marginTop: 2,
  },
  simulateButtonText: {
    color: '#FDBA74',
    fontSize: 14,
    fontWeight: '800',
    textAlign: 'center',
  },
  fallbackDetailBox: {
    borderRadius: 12,
    backgroundColor: '#081824',
    borderWidth: 1,
    borderColor: '#143242',
    padding: 11,
    gap: 5,
  },
  fallbackEventHeader: {
    color: '#E9FAF7',
    fontSize: 12.5,
    fontWeight: '800',
  },
  fallbackEventPayload: {
    color: '#B9D6E2',
    fontSize: 11.5,
    lineHeight: 17,
  },
  pushAlertBox: {
    borderRadius: 12,
    backgroundColor: '#1B160D',
    borderWidth: 1,
    borderColor: '#3A2A16',
    padding: 11,
    gap: 4,
  },
  pushAlertTitle: {
    color: '#FCD9A5',
    fontSize: 12.5,
    fontWeight: '800',
  },
  pushAlertBody: {
    color: '#C7B28E',
    fontSize: 12,
    lineHeight: 17,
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
  emergencyButton: {
    minHeight: 56,
    borderRadius: 14,
    backgroundColor: '#DC2626',
    borderWidth: 1,
    borderColor: '#FCA5A5',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
    marginTop: 4,
  },
  emergencyButtonText: {
    color: '#FFFFFF',
    fontSize: 17,
    fontWeight: '900',
    letterSpacing: 0.3,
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
