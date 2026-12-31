import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';

export interface PlateTripBinding {
  bound: boolean;
  trip_id?: string;
  vehicle_plate?: string;
  bound_at?: string;
}

export interface PlateOcrResult {
  valid: boolean;
  normalized_plate: string | null;
  plate: string | null;
  format: 'standard' | 'bharat_series' | null;
  state_code: string | null;
  state_name: string | null;
  raw_text?: string;
  candidates?: string[];
  engine?: string;
  used_ocr?: boolean;
  fallback_used?: boolean;
  message?: string;
  trip_binding?: PlateTripBinding | null;
}

interface PlateScannerModalProps {
  visible: boolean;
  onClose: () => void;
  apiBaseUrl: string;
  tripId: string | null;
  onPlateVerified: (plate: string, boundToTrip: boolean) => void;
}

const SAMPLE_PLATES = ['KA-06-AB-1234', 'KA 01 MH 9999', '24-BH-1234-AA'];

export default function PlateScannerModal({
  visible,
  onClose,
  apiBaseUrl,
  tripId,
  onPlateVerified,
}: PlateScannerModalProps) {
  const [permission, requestPermission] = useCameraPermissions();
  const cameraRef = useRef<CameraView | null>(null);
  const [manualPlate, setManualPlate] = useState('');
  const [busy, setBusy] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [statusMessage, setStatusMessage] = useState(
    'Snap the vehicle number plate or use manual/sample entry on an emulator.',
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [result, setResult] = useState<PlateOcrResult | null>(null);

  useEffect(() => {
    if (visible) {
      setErrorMessage(null);
      setCameraReady(false);
    }
  }, [visible]);

  const applyResult = useCallback(
    (nextResult: PlateOcrResult) => {
      setResult(nextResult);
      if (nextResult.valid && nextResult.normalized_plate) {
        const plate = nextResult.normalized_plate;
        const bound = Boolean(nextResult.trip_binding?.bound);
        onPlateVerified(plate, bound);
        setStatusMessage(
          bound
            ? `Plate ${plate} verified and bound to the active trip.`
            : `Plate ${plate} verified. It will bind automatically when a trip starts.`,
        );
      } else {
        setStatusMessage(
          nextResult.message ?? 'No valid Indian vehicle registration number detected.',
        );
      }
    },
    [onPlateVerified],
  );

  const submitPlateRequest = useCallback(
    async (payload: { text?: string; image_base64?: string }) => {
      if (busy) {
        return;
      }
      setBusy(true);
      setErrorMessage(null);
      setStatusMessage('Reading the vehicle registration plate...');
      try {
        const body: Record<string, string> = { ...payload };
        if (tripId) {
          body.trip_id = tripId;
        }
        const response = await fetch(`${apiBaseUrl}/api/ocr/plate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const parsed = (await response.json().catch(() => null)) as
          | PlateOcrResult
          | { detail?: string }
          | null;
        if (!response.ok) {
          const detail =
            parsed && 'detail' in parsed && typeof parsed.detail === 'string'
              ? parsed.detail
              : `Plate OCR request failed (${response.status})`;
          throw new Error(detail);
        }
        if (!parsed || !('valid' in parsed)) {
          throw new Error('Plate OCR returned an unexpected response.');
        }
        applyResult(parsed);
      } catch (error) {
        const detail = error instanceof Error ? error.message : 'Unknown OCR error';
        setErrorMessage(detail);
        setStatusMessage(`Unable to scan plate: ${detail}`);
      } finally {
        setBusy(false);
      }
    },
    [apiBaseUrl, applyResult, busy, tripId],
  );

  const handleManualSubmit = useCallback(() => {
    const text = manualPlate.trim();
    if (!text) {
      setErrorMessage('Enter a registration number or tap a sample plate.');
      return;
    }
    void submitPlateRequest({ text });
  }, [manualPlate, submitPlateRequest]);

  const handleCapture = useCallback(async () => {
    if (busy) {
      return;
    }
    if (!permission?.granted) {
      const requested = await requestPermission();
      if (!requested.granted) {
        setErrorMessage(
          'Camera permission is required to snap a plate. Use manual/sample entry below instead.',
        );
      }
      return;
    }
    const camera = cameraRef.current;
    if (!camera) {
      setErrorMessage('Camera preview is not ready yet. Try again or use manual entry.');
      return;
    }
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage('Capturing plate frame...');
    try {
      const photo = await camera.takePictureAsync({
        base64: true,
        quality: 0.55,
        exif: false,
        skipProcessing: false,
      });
      if (!photo?.base64) {
        throw new Error('Camera did not return an image payload.');
      }
      setBusy(false);
      await submitPlateRequest({ image_base64: photo.base64 });
    } catch (error) {
      const detail =
        error instanceof Error ? error.message : 'Camera capture failed on this device';
      setBusy(false);
      setErrorMessage(
        `${detail}. On emulators, use manual entry or a sample plate below.`,
      );
      setStatusMessage('Camera capture unavailable.');
    }
  }, [busy, permission?.granted, requestPermission, submitPlateRequest]);

  const bindingLabel = result?.trip_binding?.bound
    ? `Bound to trip ${result.trip_binding.trip_id ?? ''}`.trim()
    : result?.valid
      ? tripId
        ? 'Verified (not bound)'
        : 'Verified - binds when trip starts'
      : null;

  return (
    <Modal
      visible={visible}
      animationType="slide"
      transparent={false}
      onRequestClose={onClose}
    >
      <SafeAreaView style={styles.safeArea}>
        <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
          <View style={styles.headerRow}>
            <View>
              <Text style={styles.eyebrow}>PHASE 4 SECURITY</Text>
              <Text style={styles.title}>Vehicle Plate Scanner</Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Close plate scanner"
              testID="close-plate-scanner-button"
              onPress={onClose}
              style={({ pressed }) => [styles.closeButton, pressed && styles.pressed]}
            >
              <Text style={styles.closeButtonText}>Close</Text>
            </Pressable>
          </View>

          <Text style={styles.helper}>
            Snap the number plate before boarding or during an active trip. Indian standard and
            Bharat-series plates are normalized and bound to the active trip; photos are used only
            for OCR and are not stored by this screen.
          </Text>

          <View style={styles.cameraCard}>
            {permission?.granted ? (
              <CameraView
                ref={cameraRef}
                style={styles.camera}
                facing="back"
                onCameraReady={() => setCameraReady(true)}
              />
            ) : (
              <View style={styles.cameraPlaceholder}>
                <Text style={styles.placeholderTitle}>Camera permission needed</Text>
                <Text style={styles.placeholderText}>
                  Grant camera access to snap a plate, or use manual/sample entry below.
                </Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Allow camera permission"
                  testID="allow-camera-permission-button"
                  onPress={() => {
                    void requestPermission();
                  }}
                  style={({ pressed }) => [styles.secondaryButton, pressed && styles.pressed]}
                >
                  <Text style={styles.secondaryButtonText}>Allow Camera</Text>
                </Pressable>
              </View>
            )}
            {permission?.granted ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Capture vehicle plate photo"
                testID="capture-plate-button"
                disabled={busy}
                onPress={() => {
                  void handleCapture();
                }}
                style={({ pressed }) => [
                  styles.captureButton,
                  busy && styles.disabled,
                  pressed && styles.pressed,
                ]}
              >
                {busy ? (
                  <ActivityIndicator color="#04202A" />
                ) : (
                  <Text style={styles.captureButtonText}>
                    {cameraReady ? 'Capture & Read Plate' : 'Capture Plate'}
                  </Text>
                )}
              </Pressable>
            ) : null}
          </View>

          <View style={styles.card}>
            <Text style={styles.cardTitle}>Manual / Emulator Entry</Text>
            <Text style={styles.helper}>
              Use this on an emulator or when the plate is unreadable.
            </Text>
            <TextInput
              value={manualPlate}
              onChangeText={setManualPlate}
              placeholder="e.g. KA-06-AB-1234"
              placeholderTextColor="#5E7A87"
              autoCapitalize="characters"
              autoCorrect={false}
              style={styles.input}
            />
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Verify plate text"
              testID="verify-plate-text-button"
              disabled={busy}
              onPress={handleManualSubmit}
              style={({ pressed }) => [
                styles.primaryButton,
                busy && styles.disabled,
                pressed && styles.pressed,
              ]}
            >
              {busy ? (
                <ActivityIndicator color="#04202A" />
              ) : (
                <Text style={styles.primaryButtonText}>Verify Plate</Text>
              )}
            </Pressable>

            <Text style={styles.sampleLabel}>Sample Indian plates</Text>
            <View style={styles.sampleRow}>
              {SAMPLE_PLATES.map((sample) => (
                <Pressable
                  key={sample}
                  accessibilityRole="button"
                  accessibilityLabel={`Use sample plate ${sample}`}
                  testID={`sample-plate-${sample.replace(/\s+/g, '-')}`}
                  disabled={busy}
                  onPress={() => {
                    setManualPlate(sample);
                    void submitPlateRequest({ text: sample });
                  }}
                  style={({ pressed }) => [
                    styles.sampleChip,
                    busy && styles.disabled,
                    pressed && styles.pressed,
                  ]}
                >
                  <Text style={styles.sampleChipText}>{sample}</Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View style={styles.card}>
            <Text style={styles.cardTitle}>OCR Result</Text>
            <Text style={styles.helper}>{statusMessage}</Text>
            {errorMessage ? <Text style={styles.errorText}>{errorMessage}</Text> : null}
            {result ? (
              <View style={styles.resultBox}>
                <Text style={styles.resultPlate}>
                  {result.normalized_plate ?? 'No plate detected'}
                </Text>
                <Text style={styles.resultDetail}>
                  Valid: {result.valid ? 'Yes' : 'No'}
                  {result.state_code ? ` | State: ${result.state_code}` : ''}
                  {result.state_name ? ` (${result.state_name})` : ''}
                </Text>
                <Text style={styles.resultDetail}>
                  Format: {result.format ?? '-'} | Engine: {result.engine ?? '-'}
                  {typeof result.used_ocr === 'boolean'
                    ? ` | OCR: ${result.used_ocr ? 'Yes' : 'No'}`
                    : ''}
                </Text>
                {bindingLabel ? (
                  <Text style={styles.resultBound}>{bindingLabel}</Text>
                ) : null}
                {result.candidates && result.candidates.length > 1 ? (
                  <Text style={styles.resultDetail}>
                    Other candidates: {result.candidates.slice(1, 4).join(', ')}
                  </Text>
                ) : null}
              </View>
            ) : null}
            <Text style={styles.helper}>
              Active trip:{' '}
              {tripId ? `${tripId.slice(0, 12)}...` : 'None - verified plates bind when a trip starts.'}
            </Text>
          </View>
        </ScrollView>
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#06141D',
    paddingTop: Platform.OS === 'android' ? 26 : 0,
  },
  container: {
    paddingHorizontal: 18,
    paddingTop: 14,
    paddingBottom: 36,
    gap: 14,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  eyebrow: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.1,
  },
  title: {
    color: '#F1FBFF',
    fontSize: 22,
    fontWeight: '800',
    marginTop: 2,
  },
  helper: {
    color: '#8FA9B5',
    fontSize: 12.5,
    lineHeight: 18,
  },
  closeButton: {
    minHeight: 38,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
  },
  closeButtonText: {
    color: '#A5F3FC',
    fontSize: 13,
    fontWeight: '800',
  },
  cameraCard: {
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#183745',
    backgroundColor: '#0B1F2B',
    padding: 12,
    gap: 10,
  },
  camera: {
    width: '100%',
    height: 220,
    borderRadius: 12,
    overflow: 'hidden',
    backgroundColor: '#02090E',
  },
  cameraPlaceholder: {
    width: '100%',
    minHeight: 190,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#1C4656',
    backgroundColor: '#081824',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 16,
    gap: 8,
  },
  placeholderTitle: {
    color: '#F1FBFF',
    fontSize: 15,
    fontWeight: '800',
  },
  placeholderText: {
    color: '#8FA9B5',
    fontSize: 12.5,
    lineHeight: 18,
    textAlign: 'center',
  },
  secondaryButton: {
    minHeight: 40,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
    marginTop: 4,
  },
  secondaryButtonText: {
    color: '#A5F3FC',
    fontSize: 13,
    fontWeight: '800',
  },
  captureButton: {
    minHeight: 48,
    borderRadius: 13,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  captureButtonText: {
    color: '#04202A',
    fontSize: 14,
    fontWeight: '900',
  },
  card: {
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#183745',
    backgroundColor: '#0B1F2B',
    padding: 16,
    gap: 10,
  },
  cardTitle: {
    color: '#F1FBFF',
    fontSize: 16,
    fontWeight: '800',
  },
  input: {
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#1E4454',
    backgroundColor: '#081824',
    color: '#F1FBFF',
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
    letterSpacing: 0.8,
  },
  primaryButton: {
    minHeight: 46,
    borderRadius: 12,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  primaryButtonText: {
    color: '#04202A',
    fontSize: 14,
    fontWeight: '900',
  },
  sampleLabel: {
    color: '#B9D6E2',
    fontSize: 12,
    fontWeight: '700',
    marginTop: 2,
  },
  sampleRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  sampleChip: {
    borderRadius: 999,
    borderWidth: 1,
    borderColor: '#1F6B64',
    backgroundColor: '#0E3030',
    paddingHorizontal: 11,
    paddingVertical: 7,
  },
  sampleChipText: {
    color: '#5EEAD4',
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.4,
  },
  resultBox: {
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#1C4656',
    backgroundColor: '#081824',
    padding: 12,
    gap: 4,
  },
  resultPlate: {
    color: '#F8FDFF',
    fontSize: 20,
    fontWeight: '900',
    letterSpacing: 1,
  },
  resultDetail: {
    color: '#9FB9C5',
    fontSize: 12,
    lineHeight: 18,
  },
  resultBound: {
    color: '#5EEAD4',
    fontSize: 12.5,
    fontWeight: '800',
    marginTop: 2,
  },
  errorText: {
    color: '#FCA5A5',
    fontSize: 12.5,
    lineHeight: 18,
  },
  pressed: {
    opacity: 0.75,
  },
  disabled: {
    opacity: 0.55,
  },
});
