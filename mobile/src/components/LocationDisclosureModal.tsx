import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import React, { useCallback, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

export const LOCATION_DISCLOSURE_STORAGE_KEY = '@wayora/location-disclosure-consent-v1';

export const PROMINENT_DISCLOSURE_TEXT =
  'Wayora AI collects location data to monitor your trip route for unexpected deviations and share live safety updates with your trusted contacts, even when the app is closed or not in use.';

export type LocationConsentStatus = 'accepted' | 'not_now';

export interface LocationConsentRecord {
  status: LocationConsentStatus;
  decidedAt: string;
  foregroundGranted?: boolean;
  backgroundGranted?: boolean;
}

export interface DisclosureResult {
  status: LocationConsentStatus;
  foregroundGranted: boolean;
  backgroundGranted: boolean;
}

export async function getLocationConsent(): Promise<LocationConsentRecord | null> {
  try {
    const raw = await AsyncStorage.getItem(LOCATION_DISCLOSURE_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<LocationConsentRecord>;
    if (parsed.status !== 'accepted' && parsed.status !== 'not_now') {
      return null;
    }
    return {
      status: parsed.status,
      decidedAt: typeof parsed.decidedAt === 'string' ? parsed.decidedAt : new Date().toISOString(),
      foregroundGranted: parsed.foregroundGranted,
      backgroundGranted: parsed.backgroundGranted,
    };
  } catch {
    return null;
  }
}

/**
 * Strict Play Store gate: background location may only be requested after the
 * passenger has explicitly accepted the prominent disclosure. Merely viewing
 * or dismissing the disclosure ("Not Now") never satisfies this gate.
 */
export function isBackgroundLocationAllowed(
  consent: Pick<LocationConsentRecord, 'status'> | null | undefined,
): boolean {
  return consent?.status === 'accepted';
}

export async function hasAcceptedLocationDisclosure(): Promise<boolean> {
  return isBackgroundLocationAllowed(await getLocationConsent());
}

async function persistLocationConsent(record: LocationConsentRecord): Promise<void> {
  await AsyncStorage.setItem(LOCATION_DISCLOSURE_STORAGE_KEY, JSON.stringify(record));
}

interface LocationDisclosureModalProps {
  visible: boolean;
  onComplete: (result: DisclosureResult) => void;
}

export default function LocationDisclosureModal({
  visible,
  onComplete,
}: LocationDisclosureModalProps) {
  const [busy, setBusy] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleAcceptAndContinue = useCallback(async () => {
    if (busy) {
      return;
    }

    setBusy(true);
    setErrorMessage(null);
    try {
      // Only this explicit "Accept & Continue" press grants permission to request
      // ACCESS_BACKGROUND_LOCATION. Viewing or dismissing the modal never does.
      const explicitAcceptance = { status: 'accepted' as const };
      const backgroundAllowed = isBackgroundLocationAllowed(explicitAcceptance);

      // Prominent disclosure is shown first. Only now do we trigger the OS dialogs:
      // foreground location first, then background location.
      const foreground = await Location.requestForegroundPermissionsAsync();
      const foregroundGranted = foreground.status === 'granted';

      let backgroundGranted = false;
      if (foregroundGranted && backgroundAllowed) {
        const background = await Location.requestBackgroundPermissionsAsync();
        backgroundGranted = background.status === 'granted';
      }

      const record: LocationConsentRecord = {
        status: 'accepted',
        decidedAt: new Date().toISOString(),
        foregroundGranted,
        backgroundGranted,
      };
      await persistLocationConsent(record);
      onComplete({ status: 'accepted', foregroundGranted, backgroundGranted });
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to request location permissions. Please try again.',
      );
    } finally {
      setBusy(false);
    }
  }, [busy, onComplete]);

  const handleNotNow = useCallback(async () => {
    if (busy) {
      return;
    }

    setBusy(true);
    setErrorMessage(null);
    try {
      const existing = await getLocationConsent();

      // If the user already accepted previously and is only re-opening this disclosure
      // to review it, "Not Now" simply closes the review without revoking consent.
      if (existing?.status === 'accepted') {
        const [foreground, background] = await Promise.all([
          Location.getForegroundPermissionsAsync(),
          Location.getBackgroundPermissionsAsync(),
        ]);
        onComplete({
          status: 'accepted',
          foregroundGranted: foreground.status === 'granted',
          backgroundGranted: background.status === 'granted',
        });
        return;
      }

      const record: LocationConsentRecord = {
        status: 'not_now',
        decidedAt: new Date().toISOString(),
      };
      await persistLocationConsent(record);
      onComplete({ status: 'not_now', foregroundGranted: false, backgroundGranted: false });
    } catch {
      onComplete({ status: 'not_now', foregroundGranted: false, backgroundGranted: false });
    } finally {
      setBusy(false);
    }
  }, [busy, onComplete]);

  return (
    <Modal
      visible={visible}
      animationType="fade"
      presentationStyle="fullScreen"
      statusBarTranslucent={false}
      onRequestClose={() => {
        void handleNotNow();
      }}
    >
      <SafeAreaView style={styles.safeArea}>
        <ScrollView contentContainerStyle={styles.content} bounces={false}>
          <View style={styles.eyebrowPill}>
            <Text style={styles.eyebrowText}>LOCATION PERMISSION DISCLOSURE</Text>
          </View>

          <Text style={styles.title}>Before Wayora AI monitors your trip</Text>
          <Text style={styles.subtitle}>
            Your safety monitoring uses location in the background. Please read how location data is
            collected and used before continuing.
          </Text>

          <View style={styles.callout}>
            <Text style={styles.calloutText}>{PROMINENT_DISCLOSURE_TEXT}</Text>
          </View>

          <Text style={styles.sectionTitle}>How your location is used</Text>
          <View style={styles.bulletRow}>
            <Text style={styles.bulletDot}>•</Text>
            <Text style={styles.bulletText}>
              Monitors your active trip route for unexpected deviations, long detours, and
              unscheduled stops.
            </Text>
          </View>
          <View style={styles.bulletRow}>
            <Text style={styles.bulletDot}>•</Text>
            <Text style={styles.bulletText}>
              Shares live safety updates with trusted contacts you have explicitly invited and who
              have accepted.
            </Text>
          </View>
          <View style={styles.bulletRow}>
            <Text style={styles.bulletDot}>•</Text>
            <Text style={styles.bulletText}>
              Continues while the app is closed or not in use, but only during an active trip you
              started.
            </Text>
          </View>
          <View style={styles.bulletRow}>
            <Text style={styles.bulletDot}>•</Text>
            <Text style={styles.bulletText}>
              You can stop monitoring at any time by ending the trip in the app.
            </Text>
          </View>

          <Text style={styles.note}>
            After you tap Accept &amp; Continue, Android will ask for foreground location first,
            then background location. Background location access lets Wayora AI keep monitoring
            when the app is closed or not in use. Continued GPS use may reduce battery life.
          </Text>

          {errorMessage ? <Text style={styles.errorText}>{errorMessage}</Text> : null}
        </ScrollView>

        <View style={styles.footer}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Accept and continue"
            testID="location-disclosure-accept"
            disabled={busy}
            onPress={() => {
              void handleAcceptAndContinue();
            }}
            style={({ pressed }) => [
              styles.primaryButton,
              busy && styles.buttonDisabled,
              pressed && styles.buttonPressed,
            ]}
          >
            {busy ? (
              <ActivityIndicator color="#04202A" />
            ) : (
              <Text style={styles.primaryButtonText}>Accept &amp; Continue</Text>
            )}
          </Pressable>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Not now"
            testID="location-disclosure-not-now"
            disabled={busy}
            onPress={() => {
              void handleNotNow();
            }}
            style={({ pressed }) => [
              styles.secondaryButton,
              busy && styles.buttonDisabled,
              pressed && styles.buttonPressed,
            ]}
          >
            <Text style={styles.secondaryButtonText}>Not Now</Text>
          </Pressable>
        </View>
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#07131C',
    paddingTop: Platform.OS === 'android' ? 28 : 0,
  },
  content: {
    paddingHorizontal: 24,
    paddingTop: 24,
    paddingBottom: 28,
  },
  eyebrowPill: {
    alignSelf: 'flex-start',
    borderRadius: 999,
    borderWidth: 1,
    borderColor: '#1F5C63',
    backgroundColor: '#0B2733',
    paddingHorizontal: 12,
    paddingVertical: 6,
    marginBottom: 18,
  },
  eyebrowText: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.2,
  },
  title: {
    color: '#F2FBFF',
    fontSize: 28,
    lineHeight: 34,
    fontWeight: '800',
    marginBottom: 12,
  },
  subtitle: {
    color: '#9DB7C4',
    fontSize: 15,
    lineHeight: 22,
    marginBottom: 20,
  },
  callout: {
    borderLeftWidth: 4,
    borderLeftColor: '#14B8A6',
    backgroundColor: '#0E2633',
    borderRadius: 14,
    padding: 18,
    marginBottom: 24,
  },
  calloutText: {
    color: '#F2FBFF',
    fontSize: 17,
    lineHeight: 26,
    fontWeight: '600',
  },
  sectionTitle: {
    color: '#D9F7F2',
    fontSize: 15,
    fontWeight: '700',
    marginBottom: 12,
  },
  bulletRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    marginBottom: 10,
  },
  bulletDot: {
    color: '#2DD4BF',
    fontSize: 18,
    lineHeight: 22,
    width: 20,
  },
  bulletText: {
    flex: 1,
    color: '#B7CCD7',
    fontSize: 14,
    lineHeight: 21,
  },
  note: {
    marginTop: 16,
    color: '#8FA9B5',
    fontSize: 13,
    lineHeight: 20,
    backgroundColor: '#0B1E29',
    borderRadius: 12,
    padding: 14,
  },
  errorText: {
    marginTop: 14,
    color: '#FCA5A5',
    fontSize: 13,
    lineHeight: 19,
  },
  footer: {
    paddingHorizontal: 24,
    paddingTop: 12,
    paddingBottom: 18,
    borderTopWidth: 1,
    borderTopColor: '#12303D',
    backgroundColor: '#07131C',
    gap: 10,
  },
  primaryButton: {
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 18,
  },
  primaryButtonText: {
    color: '#04202A',
    fontSize: 16,
    fontWeight: '800',
  },
  secondaryButton: {
    minHeight: 48,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#244453',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 18,
  },
  secondaryButtonText: {
    color: '#C7DCE5',
    fontSize: 15,
    fontWeight: '700',
  },
  buttonDisabled: {
    opacity: 0.55,
  },
  buttonPressed: {
    opacity: 0.8,
  },
});
