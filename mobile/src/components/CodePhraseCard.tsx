import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import {
  DEFAULT_CODE_PHRASE,
  formatVoiceGuardDetail,
  formatVoiceGuardLabel,
  getVoiceGuardSnapshot,
  initializeVoiceCodePhrase,
  saveCodePhrase,
  setVoiceGuardEnabled,
  simulateSpokenPhrase,
  subscribeToVoiceGuard,
  syncVoiceGuardForTrip,
} from '../services/voiceCodePhrase';
import type { VoiceCodePhraseSnapshot } from '../services/voiceCodePhrase';

interface CodePhraseCardProps {
  apiBaseUrl: string;
  tripId: string | null;
  isTracking: boolean;
  latitude: number | null;
  longitude: number | null;
}

export default function CodePhraseCard({
  apiBaseUrl,
  tripId,
  isTracking,
  latitude,
  longitude,
}: CodePhraseCardProps) {
  const [snapshot, setSnapshot] = useState<VoiceCodePhraseSnapshot>(() =>
    getVoiceGuardSnapshot(),
  );
  const [phraseInput, setPhraseInput] = useState('');
  const [testPhraseInput, setTestPhraseInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [testing, setTesting] = useState(false);
  const [feedback, setFeedback] = useState(
    'Set a personal phrase only you know. Voice Guard stays discreet on this phone.',
  );

  useEffect(() => {
    let mounted = true;
    const unsubscribe = subscribeToVoiceGuard((nextSnapshot) => {
      if (mounted) {
        setSnapshot(nextSnapshot);
      }
    });
    void initializeVoiceCodePhrase().then((nextSnapshot) => {
      if (!mounted) {
        return;
      }
      setSnapshot(nextSnapshot);
      setPhraseInput((current) => (current ? current : nextSnapshot.codePhrase));
    });
    return () => {
      mounted = false;
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!snapshot.initialized) {
      return;
    }
    void syncVoiceGuardForTrip(isTracking ? tripId : null, {
      lat: latitude,
      lng: longitude,
    });
  }, [isTracking, tripId, latitude, longitude, snapshot.initialized, snapshot.enabled]);

  const handleSavePhrase = useCallback(async () => {
    if (saving) {
      return;
    }
    setSaving(true);
    try {
      const result = await saveCodePhrase(phraseInput || DEFAULT_CODE_PHRASE, apiBaseUrl);
      setPhraseInput(result.phrase);
      setFeedback(
        result.synced
          ? 'Reminder saved.'
          : 'Saved on this device. Server sync is unavailable right now.',
      );
    } catch (error) {
      setFeedback(
        error instanceof Error ? error.message : 'Enter a discreet phrase of two or more words.',
      );
    } finally {
      setSaving(false);
    }
  }, [apiBaseUrl, phraseInput, saving]);

  const handleToggleListening = useCallback(async () => {
    if (toggling) {
      return;
    }
    setToggling(true);
    try {
      const next = await setVoiceGuardEnabled(!snapshot.enabled);
      setFeedback(next.enabled ? 'Hands-free listening on.' : 'Hands-free listening off.');
    } catch {
      setFeedback('Voice Guard is unchanged.');
    } finally {
      setToggling(false);
    }
  }, [snapshot.enabled, toggling]);

  const handleSimulatePhrase = useCallback(async () => {
    if (testing) {
      return;
    }
    setTesting(true);
    try {
      const transcript = testPhraseInput.trim() || snapshot.codePhrase;
      const result = await simulateSpokenPhrase({
        transcript,
        tripId: isTracking && tripId ? tripId : null,
        lat: latitude,
        lng: longitude,
        apiBaseUrl,
      });
      // Keep the confirmation deliberately calm and inconspicuous.
      setFeedback(result.triggered ? 'Reminder saved' : 'Nothing to remind.');
    } catch {
      setFeedback('Nothing to remind.');
    } finally {
      setTesting(false);
    }
  }, [
    apiBaseUrl,
    isTracking,
    latitude,
    longitude,
    snapshot.codePhrase,
    testPhraseInput,
    testing,
    tripId,
  ]);

  const activeTrip = Boolean(isTracking && tripId);
  const statusPillLabel = snapshot.enabled
    ? snapshot.status === 'listening'
      ? 'Listening'
      : 'On'
    : 'Off';

  return (
    <View style={styles.card} testID="voice-guard-card">
      <View style={styles.cardHeader}>
        <Text style={styles.cardTitle}>Discreet Voice Guard</Text>
        <View style={[styles.statusPill, snapshot.enabled && styles.statusPillActive]}>
          <Text
            style={[
              styles.statusPillText,
              snapshot.enabled && styles.statusPillTextActive,
            ]}
          >
            {statusPillLabel}
          </Text>
        </View>
      </View>

      <Text style={styles.helper}>
        Say your personal phrase during a ride to silently escalate to Level-3 SOS, start the
        encrypted ambient audio blackbox, and queue an offline SMS fallback if cellular data is
        unavailable. This phone stays calm: no siren, no red screen, no vibration.
      </Text>

      <View style={styles.detailRows}>
        <Text style={styles.detailText}>
          Voice guard: {formatVoiceGuardLabel(snapshot)}
        </Text>
        <Text style={styles.helper}>
          {formatVoiceGuardDetail(snapshot, activeTrip)}
        </Text>
        {snapshot.lastTriggerAt && snapshot.lastAck ? (
          <Text style={styles.detailText}>Last reminder: {snapshot.lastAck}</Text>
        ) : null}
        {snapshot.status === 'error' && snapshot.lastError ? (
          <Text style={styles.helper}>{snapshot.lastError}</Text>
        ) : null}
      </View>

      <View style={styles.inputGroup}>
        <Text style={styles.inputLabel}>Personal discreet code phrase</Text>
        <TextInput
          testID="voice-guard-phrase-input"
          value={phraseInput}
          onChangeText={setPhraseInput}
          placeholder={DEFAULT_CODE_PHRASE}
          placeholderTextColor="#5E7A87"
          autoCapitalize="none"
          autoCorrect={false}
          style={styles.textInput}
        />
      </View>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Save discreet code phrase"
        testID="voice-guard-save-button"
        disabled={saving}
        onPress={() => {
          void handleSavePhrase();
        }}
        style={({ pressed }) => [
          styles.saveButton,
          saving && styles.buttonDisabled,
          pressed && styles.buttonPressed,
        ]}
      >
        {saving ? (
          <ActivityIndicator color="#A5F3FC" />
        ) : (
          <Text style={styles.saveButtonText}>Save Discreet Phrase</Text>
        )}
      </Pressable>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Toggle hands-free voice listening"
        testID="voice-guard-toggle-button"
        disabled={toggling}
        onPress={() => {
          void handleToggleListening();
        }}
        style={({ pressed }) => [
          styles.toggleButton,
          snapshot.enabled && styles.toggleButtonActive,
          toggling && styles.buttonDisabled,
          pressed && styles.buttonPressed,
        ]}
      >
        <Text
          style={[
            styles.toggleButtonText,
            snapshot.enabled && styles.toggleButtonTextActive,
          ]}
        >
          Hands-free Listening: {snapshot.enabled ? 'ON' : 'OFF'}
        </Text>
      </Pressable>

      <View style={styles.testBox}>
        <Text style={styles.inputLabel}>Simulate Spoken Phrase (silent test)</Text>
        <TextInput
          testID="voice-guard-test-input"
          value={testPhraseInput}
          onChangeText={setTestPhraseInput}
          placeholder={snapshot.codePhrase || DEFAULT_CODE_PHRASE}
          placeholderTextColor="#5E7A87"
          autoCapitalize="none"
          autoCorrect={false}
          style={styles.textInput}
        />
        <View style={styles.testButtonRow}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Use current phrase for test"
            testID="voice-guard-use-phrase-button"
            onPress={() => setTestPhraseInput(snapshot.codePhrase)}
            style={({ pressed }) => [styles.smallButton, pressed && styles.buttonPressed]}
          >
            <Text style={styles.smallButtonText}>Use Current Phrase</Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Simulate spoken phrase"
            testID="voice-guard-simulate-button"
            disabled={testing}
            onPress={() => {
              void handleSimulatePhrase();
            }}
            style={({ pressed }) => [
              styles.simulateButton,
              testing && styles.buttonDisabled,
              pressed && styles.buttonPressed,
            ]}
          >
            {testing ? (
              <ActivityIndicator color="#04202A" />
            ) : (
              <Text style={styles.simulateButtonText}>Simulate Spoken Phrase</Text>
            )}
          </Pressable>
        </View>
        <Text style={styles.feedbackText} testID="voice-guard-feedback">
          {feedback}
        </Text>
      </View>

      <Text style={styles.helper}>
        Speech is matched on-device against your locally stored phrase and is never recorded or
        saved by Wayora AI. Only a matched phrase triggers the silent SOS request. In builds
        without the native speech-recognition module (for example Expo Go), use the silent test
        above.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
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
  statusPill: {
    borderRadius: 999,
    backgroundColor: '#0E2230',
    borderWidth: 1,
    borderColor: '#244453',
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  statusPillActive: {
    backgroundColor: '#0B2F2C',
    borderColor: '#1E6B62',
  },
  statusPillText: {
    color: '#9FB9C5',
    fontSize: 11,
    fontWeight: '800',
  },
  statusPillTextActive: {
    color: '#5EEAD4',
  },
  helper: {
    color: '#8FA9B5',
    fontSize: 12.5,
    lineHeight: 18,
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
  toggleButton: {
    minHeight: 42,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#244453',
    backgroundColor: '#081824',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  toggleButtonActive: {
    borderColor: '#1E6B62',
    backgroundColor: '#0B2F2C',
  },
  toggleButtonText: {
    color: '#C7DCE5',
    fontSize: 13,
    fontWeight: '800',
  },
  toggleButtonTextActive: {
    color: '#5EEAD4',
  },
  testBox: {
    borderRadius: 12,
    backgroundColor: '#081824',
    borderWidth: 1,
    borderColor: '#143242',
    padding: 11,
    gap: 8,
  },
  testButtonRow: {
    flexDirection: 'row',
    gap: 8,
  },
  smallButton: {
    flex: 1,
    minHeight: 44,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#244453',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 8,
  },
  smallButtonText: {
    color: '#C7DCE5',
    fontSize: 12,
    fontWeight: '800',
    textAlign: 'center',
  },
  simulateButton: {
    flex: 1.3,
    minHeight: 44,
    borderRadius: 11,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 8,
  },
  simulateButtonText: {
    color: '#04202A',
    fontSize: 12.5,
    fontWeight: '900',
    textAlign: 'center',
  },
  feedbackText: {
    color: '#B9D6E2',
    fontSize: 12.5,
    lineHeight: 18,
    fontWeight: '700',
  },
  buttonDisabled: {
    opacity: 0.45,
  },
  buttonPressed: {
    opacity: 0.8,
  },
});
