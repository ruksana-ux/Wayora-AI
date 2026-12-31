import React, { useCallback, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Linking,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

export const PRIVACY_POLICY_URL = 'https://ruksana-ux.github.io/Wayora-AI/privacy.html';
export const DATA_DELETION_ENDPOINT = 'DELETE /api/users/me/data';
export const DATA_RETENTION_DAYS = 90;
export const AUDIO_EVIDENCE_RETENTION_DAYS = 7;

interface PrivacyDataSafetyModalProps {
  visible: boolean;
  onClose: () => void;
  apiBaseUrl: string;
}

interface DeletionCounts {
  trips?: number;
  trusted_contacts?: number;
  trip_shares?: number;
  audit_events?: number;
  device_tokens?: number;
  audio_chunks?: number;
  code_phrase_configs?: number;
  user_account?: number;
}

interface DeletionResponse {
  deleted?: boolean;
  scope?: string;
  deleted_counts?: DeletionCounts;
  message?: string;
  retention_note?: string;
}

const RETENTION_ROWS: Array<{ label: string; value: string }> = [
  {
    label: 'Live GPS breadcrumbs',
    value: 'Rolling in-memory buffer of the last 30 points; cleared when the trip ends.',
  },
  {
    label: 'Stored trips, routes, audit events & contacts',
    value: `Up to ${DATA_RETENTION_DAYS} days in pilot deployments, then deleted; or immediately on request.`,
  },
  {
    label: 'On-device emergency settings',
    value: 'Stored in AsyncStorage until you clear them, delete the data, or uninstall the app.',
  },
  {
    label: 'Vehicle plate & OCR photo',
    value: 'Plate photo is processed for OCR and not stored by the app; the normalized plate is bound to the active trip.',
  },
  {
    label: 'Encrypted ambient audio chunks',
    value: `15-second chunks record only during Level-2/Level-3 risk alerts, are encrypted at rest, and expire automatically after ${AUDIO_EVIDENCE_RETENTION_DAYS} days or on deletion.`,
  },
  {
    label: 'Discreet Voice Guard phrase',
    value: 'The phrase is stored locally in AsyncStorage and as a salted SHA-256 hash on the backend; speech transcripts are matched on-device and never stored, and the hashed config is deleted with your data.',
  },
];

export default function PrivacyDataSafetyModal({
  visible,
  onClose,
  apiBaseUrl,
}: PrivacyDataSafetyModalProps) {
  const [deleting, setDeleting] = useState(false);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const performDeletion = useCallback(async () => {
    setDeleting(true);
    setDeleteError(null);
    setDeleteMessage(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/users/me/data`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        const detail = await response.text().catch(() => '');
        throw new Error(
          `Deletion API ${response.status}${detail ? `: ${detail.slice(0, 160)}` : ''}`,
        );
      }
      const result = (await response.json()) as DeletionResponse;
      const counts = result.deleted_counts ?? {};
      const summary = [
        `${counts.trips ?? 0} trip(s)`,
        `${counts.trusted_contacts ?? 0} contact(s)`,
        `${counts.trip_shares ?? 0} share link(s)`,
        `${counts.audit_events ?? 0} audit event(s)`,
        `${counts.audio_chunks ?? 0} encrypted audio chunk(s)`,
        `${counts.code_phrase_configs ?? 0} code-phrase config(s)`,
        `${counts.device_tokens ?? 0} push token(s)`,
        counts.user_account ? 'account' : '',
      ]
        .filter(Boolean)
        .join(', ');
      setDeleteMessage(
        `Permanent deletion complete (${result.scope ?? 'anonymous'} scope): ${summary}.`,
      );
    } catch (error) {
      setDeleteError(
        error instanceof Error
          ? error.message
          : 'Unable to reach the deletion endpoint. Check your connection and try again.',
      );
    } finally {
      setDeleting(false);
    }
  }, [apiBaseUrl]);

  const handleDeleteRequest = useCallback(() => {
    Alert.alert(
      'Delete all stored Wayora AI data?',
      `This calls ${DATA_DELETION_ENDPOINT} and permanently deletes trip records, GPS route history, trusted contacts, share links, audit events, encrypted ambient audio chunks, the hashed voice code-phrase config and push tokens for your account/device scope. This cannot be undone.`,
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Delete Permanently',
          style: 'destructive',
          onPress: () => {
            void performDeletion();
          },
        },
      ],
    );
  }, [performDeletion]);

  const handleOpenPolicy = useCallback(async () => {
    try {
      await Linking.openURL(PRIVACY_POLICY_URL);
    } catch {
      setDeleteError('Unable to open the online privacy policy in a browser.');
    }
  }, []);

  return (
    <Modal
      visible={visible}
      animationType="slide"
      presentationStyle="fullScreen"
      onRequestClose={onClose}
    >
      <SafeAreaView style={styles.safeArea}>
        <ScrollView contentContainerStyle={styles.content} bounces={false}>
          <View style={styles.eyebrowPill}>
            <Text style={styles.eyebrowText}>GOOGLE PLAY DATA SAFETY</Text>
          </View>
          <Text style={styles.title}>Privacy &amp; Data Safety</Text>
          <Text style={styles.subtitle}>
            Last updated: 31 December 2026. Wayora AI only processes location and safety data to
            monitor trips you explicitly start. We do not sell personal data or use it for
            advertising.
          </Text>

          <View style={styles.callout}>
            <Text style={styles.calloutText}>
              Your GPS breadcrumbs, trusted contact numbers and live safety updates are encrypted in
              transit (HTTPS/WSS), kept only for a limited retention window, and permanently deleted
              when you request deletion. Ambient audio chunks recorded during Level-2/Level-3 risk
              alerts are encrypted at rest and expire after {AUDIO_EVIDENCE_RETENTION_DAYS} days. The
              Discreet Voice Guard matches your code phrase on-device and never stores speech
              transcripts; the backend stores only a salted hash of the phrase.
            </Text>
          </View>

          <Text style={styles.sectionTitle}>1. Location &amp; GPS breadcrumbs</Text>
          <Text style={styles.bodyText}>
            During an active trip, validated GPS samples (latitude, longitude, speed, accuracy and
            timestamp) are sent to the Wayora AI FastAPI backend over HTTPS and streamed to your
            session over WSS. Stationary GPS jitter is filtered on-device: readings with accuracy
            worse than 25 m or a reported stationary speed below 0.5 m/s are discarded. Polling
            adapts to preserve battery — every 20 seconds while on-route and every 5 seconds while
            off-route or at elevated risk.
          </Text>
          <Text style={styles.bodyText}>
            The backend keeps only a short rolling in-memory telemetry buffer (last 30 points) for
            live corridor checks and clears it when the trip ends. Stored trip summaries, route
            geometry and audit events are retained only within the retention limits below.
          </Text>

          <Text style={styles.sectionTitle}>2. Trusted contacts &amp; emergency SMS</Text>
          <Text style={styles.bodyText}>
            Trusted contact numbers you enter are stored on-device in AsyncStorage for the offline
            SIM SMS fallback, and may be saved to your Wayora AI account when you add them through
            the API. They are used only for the safety alerts and SOS actions you explicitly
            trigger. Offline SMS opens your phone&apos;s messaging app with a compact emergency
            payload; Wayora AI does not verify delivery, and contacts must consent before receiving
            alerts.
          </Text>

          <Text style={styles.sectionTitle}>
            3. Vehicle plate OCR, encrypted audio blackbox &amp; Discreet Voice Guard
          </Text>
          <Text style={styles.bodyText}>
            When you scan a vehicle plate, the camera image is sent to the Wayora AI OCR endpoint
            only to read and normalize the Indian registration number and bind it to your active
            trip. The photo is not stored by the app; the normalized plate and binding audit event
            are saved with the trip. Camera access is requested only when you tap scan.
          </Text>
          <Text style={styles.bodyText}>
            During a Level-2 or Level-3 risk alert on an active trip, the app records short
            15-second ambient audio chunks while the alert remains active and stops cleanly when
            the risk resolves or the trip ends. Chunks are encrypted in transit (HTTPS/WSS) and at
            rest on the backend, stored with a SHA-256 integrity checksum, and automatically
            purged after {AUDIO_EVIDENCE_RETENTION_DAYS} days (at startup, trip completion, or via
            the purge endpoint), as well as immediately when you delete your data. Microphone access
            is required for this blackbox and can be denied or revoked in system settings.
          </Text>
          <Text style={styles.bodyText}>
            The optional Discreet Voice Guard uses your phone&apos;s speech recognition (when the
            native module is available) to match your personal code phrase on-device. Transcripts
            are not recorded, stored, or uploaded except that a matched phrase is sent to{' '}
            <Text style={styles.monoText}>POST /api/trips/{'{trip_id}'}/silent-sos</Text> so the
            backend can verify the phrase and escalate a silent Level-3 SOS. The backend stores only
            a salted SHA-256 hash of your configured phrase and never stores raw transcripts. Turning
            hands-free listening OFF stops matching immediately; manual simulation works without
            microphone access.
          </Text>

          <Text style={styles.sectionTitle}>4. Encryption in transit and at rest</Text>
          <Text style={styles.bodyText}>
            Production API calls use HTTPS (TLS) and live streams use WSS (TLS). In local
            development the app may connect to a local HTTP emulator host; never expose that
            development backend publicly. Ambient audio evidence chunks are encrypted at rest with
            symmetric cryptography (Fernet when available, otherwise authenticated HMAC-SHA256
            stream encryption) and stored outside the public API. Push device tokens are stored
            only as registered device records and are deleted with your data.
          </Text>

          <Text style={styles.sectionTitle}>5. Retention limits</Text>
          <View style={styles.retentionTable}>
            {RETENTION_ROWS.map((row) => (
              <View key={row.label} style={styles.retentionRow}>
                <Text style={styles.retentionLabel}>{row.label}</Text>
                <Text style={styles.retentionValue}>{row.value}</Text>
              </View>
            ))}
          </View>

          <Text style={styles.sectionTitle}>6. Permanent deletion on request</Text>
          <Text style={styles.bodyText}>
            You can permanently delete your stored Wayora AI data at any time by calling{' '}
            <Text style={styles.monoText}>{DATA_DELETION_ENDPOINT}</Text> in the backend. For an
            authenticated account it deletes that account&apos;s trips, GPS route records, trusted
            contacts, shared-trip links, audit events, encrypted ambient audio chunks, the hashed
            voice code-phrase config, push tokens and account row; for an anonymous device scope it
            deletes only anonymous records.
            In-memory live trip caches for deleted trips are cleared. Deletion is irreversible.
          </Text>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Delete my stored data"
            testID="delete-my-data-button"
            disabled={deleting}
            onPress={handleDeleteRequest}
            style={({ pressed }) => [
              styles.deleteButton,
              deleting && styles.buttonDisabled,
              pressed && styles.buttonPressed,
            ]}
          >
            {deleting ? (
              <ActivityIndicator color="#FEE2E2" />
            ) : (
              <Text style={styles.deleteButtonText}>Delete My Stored Data</Text>
            )}
          </Pressable>
          {deleteMessage ? <Text style={styles.successText}>{deleteMessage}</Text> : null}
          {deleteError ? <Text style={styles.errorText}>{deleteError}</Text> : null}

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Open online privacy policy"
            onPress={() => {
              void handleOpenPolicy();
            }}
            style={({ pressed }) => [styles.policyButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.policyButtonText}>Open Online Privacy Policy</Text>
          </Pressable>
          <Text style={styles.policyUrl} selectable>
            {PRIVACY_POLICY_URL}
          </Text>
        </ScrollView>

        <View style={styles.footer}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Close privacy and data safety"
            testID="close-privacy-modal-button"
            onPress={onClose}
            style={({ pressed }) => [styles.closeButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.closeButtonText}>Close</Text>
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
    paddingHorizontal: 22,
    paddingTop: 22,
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
    marginBottom: 16,
  },
  eyebrowText: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.2,
  },
  title: {
    color: '#F2FBFF',
    fontSize: 27,
    lineHeight: 33,
    fontWeight: '800',
    marginBottom: 10,
  },
  subtitle: {
    color: '#9DB7C4',
    fontSize: 14,
    lineHeight: 21,
    marginBottom: 18,
  },
  callout: {
    borderLeftWidth: 4,
    borderLeftColor: '#14B8A6',
    backgroundColor: '#0E2633',
    borderRadius: 14,
    padding: 16,
    marginBottom: 20,
  },
  calloutText: {
    color: '#F2FBFF',
    fontSize: 15,
    lineHeight: 23,
    fontWeight: '600',
  },
  sectionTitle: {
    color: '#D9F7F2',
    fontSize: 15,
    fontWeight: '800',
    marginTop: 14,
    marginBottom: 8,
  },
  bodyText: {
    color: '#B7CCD7',
    fontSize: 13.5,
    lineHeight: 21,
    marginBottom: 8,
  },
  monoText: {
    color: '#5EEAD4',
    fontWeight: '800',
  },
  retentionTable: {
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#143242',
    backgroundColor: '#081824',
    overflow: 'hidden',
  },
  retentionRow: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#143242',
    gap: 3,
  },
  retentionLabel: {
    color: '#E9FAF7',
    fontSize: 12.5,
    fontWeight: '800',
  },
  retentionValue: {
    color: '#9DB7C4',
    fontSize: 12,
    lineHeight: 17,
  },
  deleteButton: {
    minHeight: 50,
    borderRadius: 13,
    backgroundColor: '#7F1D1D',
    borderWidth: 1,
    borderColor: '#B91C1C',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 16,
    marginTop: 14,
  },
  deleteButtonText: {
    color: '#FEE2E2',
    fontSize: 14.5,
    fontWeight: '800',
  },
  successText: {
    marginTop: 10,
    color: '#86EFAC',
    fontSize: 12.5,
    lineHeight: 18,
  },
  errorText: {
    marginTop: 10,
    color: '#FCA5A5',
    fontSize: 12.5,
    lineHeight: 18,
  },
  policyButton: {
    minHeight: 46,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
    marginTop: 16,
  },
  policyButtonText: {
    color: '#A5F3FC',
    fontSize: 13.5,
    fontWeight: '800',
  },
  policyUrl: {
    marginTop: 8,
    color: '#7F9AA7',
    fontSize: 11,
    textAlign: 'center',
  },
  footer: {
    paddingHorizontal: 22,
    paddingTop: 10,
    paddingBottom: 16,
    borderTopWidth: 1,
    borderTopColor: '#12303D',
    backgroundColor: '#07131C',
  },
  closeButton: {
    minHeight: 48,
    borderRadius: 13,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 18,
  },
  closeButtonText: {
    color: '#04202A',
    fontSize: 15,
    fontWeight: '800',
  },
  buttonDisabled: {
    opacity: 0.55,
  },
  buttonPressed: {
    opacity: 0.8,
  },
});
