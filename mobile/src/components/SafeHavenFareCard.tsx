import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Linking,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  View,
} from 'react-native';

export interface SafeHaven {
  name: string;
  category: string;
  category_label: string;
  is_safe_haven?: boolean;
  is_24x7?: boolean;
  is_24x7_verified?: boolean;
  verification_status?: string;
  priority?: number;
  lat?: number;
  lng?: number;
  distance_m: number;
  distance_km?: number;
  bearing_deg?: number;
  direction?: string;
  direction_label?: string;
  phone?: string | null;
  opening_hours?: string | null;
  address?: string | null;
  google_maps_navigation_url?: string;
  navigation_url?: string;
  verification_note?: string;
}

interface Helpline {
  number: string;
  name?: string;
  scope?: string;
  notes?: string;
}

interface SafeHavensResponse {
  results?: SafeHaven[];
  primary_helplines?: Helpline[];
  helplines?: Helpline[];
}

export interface FareAuditReceipt {
  receipt_type: string;
  receipt_version?: string;
  receipt_id: string;
  generated_at: string;
  trip?: {
    trip_id?: string;
    destination_label?: string | null;
    planned_distance_m?: number;
    planned_distance_km?: number;
    actual_distance_m?: number;
    actual_distance_km?: number;
    actual_duration_s?: number;
    distance_source?: string;
    duration_source?: string;
  };
  tariff?: {
    vehicle_type?: string;
    label?: string;
    jurisdiction?: string;
    base_fare_inr?: number;
    per_km_inr?: number;
    advisory_id?: string;
    night_surcharge?: {
      window?: string;
      is_night?: boolean;
      multiplier?: number;
      hour_ist?: number;
    };
    waiting?: {
      minutes?: number;
      charged_inr?: number;
    };
    grounding?: {
      citations?: Array<{ id?: string; title?: string }>;
    };
  };
  route_audit?: {
    classification?: string;
    classification_label?: string;
    is_potential_fare_padding?: boolean;
    distance_inflation_pct?: number;
    duration_increase_pct?: number;
    traffic_congestion_ratio?: number;
    documented_diversion?: boolean;
    traffic_justification?: string;
    explanation?: string;
  };
  fare_breakdown?: {
    expected_fare_inr?: number;
    actual_route_tariff_inr?: number;
    actual_fare_inr?: number;
    overcharge_inr?: number;
    tariff_excess_inr?: number;
    expected?: { formula?: string };
    actual_route_tariff?: { formula?: string };
  };
  verdict?: {
    status?: string;
    label?: string;
    is_potential_overcharge?: boolean;
    is_potential_fare_padding_detour?: boolean;
    traffic_or_roadblock_justified?: boolean;
    reasons?: string[];
    passenger_actions?: string[];
    disclaimer?: string;
  };
  integrity?: {
    algorithm?: string;
    canonical_payload_sha256?: string;
    signature_hmac_sha256?: string;
  };
}

interface SafeHavenFareCardProps {
  apiBaseUrl: string;
  tripId: string | null;
  latitude: number | null;
  longitude: number | null;
}

const DEFAULT_HELPLINES: Helpline[] = [
  { number: '112', name: 'Unified Emergency' },
  { number: '181', name: "Women's Helpline" },
  { number: '1091', name: 'Women Helpline (Bengaluru)' },
];

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(
      `API ${response.status}${detail ? `: ${detail.slice(0, 140)}` : ''}`,
    );
  }
  return (await response.json()) as T;
}

function currentIstHour(): number {
  const shifted = new Date(Date.now() + 5.5 * 60 * 60 * 1000);
  return shifted.getUTCHours();
}

function formatDistance(haven: SafeHaven): string {
  const meters = Number(haven.distance_m);
  if (!Number.isFinite(meters)) {
    return 'Distance unavailable';
  }
  if (meters >= 1000) {
    return `${(meters / 1000).toFixed(2)} km`;
  }
  return `${Math.round(meters)} m`;
}

function formatInr(value: number | undefined | null): string {
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount)) {
    return '₹0.00';
  }
  return `₹${amount.toFixed(2)}`;
}

function hasCoordinate(value: number | null): value is number {
  return value !== null && Number.isFinite(value);
}

export default function SafeHavenFareCard({
  apiBaseUrl,
  tripId,
  latitude,
  longitude,
}: SafeHavenFareCardProps) {
  const [havens, setHavens] = useState<SafeHaven[]>([]);
  const [helplines, setHelplines] = useState<Helpline[]>(DEFAULT_HELPLINES);
  const [havensLoading, setHavensLoading] = useState(false);
  const [havensError, setHavensError] = useState<string | null>(null);
  const [havensRefreshKey, setHavensRefreshKey] = useState(0);

  const [vehicleType, setVehicleType] = useState<'auto' | 'cab'>('auto');
  const [receipt, setReceipt] = useState<FareAuditReceipt | null>(null);
  const [fareLoading, setFareLoading] = useState(false);
  const [fareError, setFareError] = useState<string | null>(null);
  const [fareRefreshKey, setFareRefreshKey] = useState(0);
  const [receiptVisible, setReceiptVisible] = useState(false);

  const hasFix = hasCoordinate(latitude) && hasCoordinate(longitude);

  useEffect(() => {
    if (!hasFix || latitude === null || longitude === null) {
      setHavens([]);
      setHavensError(null);
      setHavensLoading(false);
      return;
    }

    let cancelled = false;
    setHavensLoading(true);
    setHavensError(null);
    const url =
      `${apiBaseUrl}/api/safe-havens?lat=${latitude.toFixed(6)}&lng=${longitude.toFixed(6)}` +
      '&radius_m=5000&limit=5&country=IN';
    fetchJson<SafeHavensResponse>(url)
      .then((data) => {
        if (cancelled) {
          return;
        }
        setHavens(Array.isArray(data.results) ? data.results : []);
        if (Array.isArray(data.primary_helplines) && data.primary_helplines.length > 0) {
          setHelplines(data.primary_helplines);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setHavensError(
            error instanceof Error ? error.message : 'Unable to load nearby safe havens.',
          );
        }
      })
      .finally(() => {
        if (!cancelled) {
          setHavensLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [apiBaseUrl, hasFix, havensRefreshKey, latitude, longitude]);

  useEffect(() => {
    if (!tripId) {
      setReceipt(null);
      setFareError(null);
      setFareLoading(false);
      return;
    }

    let cancelled = false;
    const loadReceipt = async (showSpinner: boolean) => {
      if (showSpinner) {
        setFareLoading(true);
      }
      try {
        const url =
          `${apiBaseUrl}/api/trips/${encodeURIComponent(tripId)}/fare-audit` +
          `?vehicle_type=${vehicleType}&hour=${currentIstHour()}`;
        const data = await fetchJson<FareAuditReceipt>(url);
        if (!cancelled) {
          setReceipt(data);
          setFareError(null);
        }
      } catch (error) {
        if (!cancelled) {
          setFareError(
            error instanceof Error ? error.message : 'Unable to load fare audit receipt.',
          );
        }
      } finally {
        if (!cancelled && showSpinner) {
          setFareLoading(false);
        }
      }
    };

    void loadReceipt(true);
    const timer = setInterval(() => {
      void loadReceipt(false);
    }, 15_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [apiBaseUrl, fareRefreshKey, tripId, vehicleType]);

  const handleNavigateToSafeHaven = useCallback(async (haven: SafeHaven) => {
    const target = haven.google_maps_navigation_url || haven.navigation_url;
    if (!target) {
      setHavensError('Navigation link is unavailable for this safe haven.');
      return;
    }
    try {
      await Linking.openURL(target);
    } catch {
      setHavensError('Unable to open Google Maps navigation on this device.');
    }
  }, []);

  const handleShareReceipt = useCallback(async () => {
    if (!receipt) {
      return;
    }
    try {
      await Share.share({
        title: 'Wayora AI Trip Fare & Route Audit Receipt',
        message: JSON.stringify(receipt, null, 2),
      });
    } catch {
      setFareError('Unable to open the share/export sheet on this device.');
    }
  }, [receipt]);

  const nearest = havens.length > 0 ? havens[0] : null;
  const additionalHavens = havens.slice(1, 3);
  const verdictIsOvercharge = receipt?.verdict?.is_potential_overcharge === true;
  const verdictLabel =
    receipt?.verdict?.label ??
    (verdictIsOvercharge
      ? `Potential Overcharge: +${formatInr(receipt?.fare_breakdown?.overcharge_inr)}`
      : 'Fair Route');

  return (
    <View style={styles.card}>
      <View style={styles.cardHeader}>
        <Text style={styles.cardTitle}>Safe Haven &amp; Fare Audit</Text>
        <View style={styles.livePill}>
          <View style={styles.liveDot} />
          <Text style={styles.livePillText}>LIVE</Text>
        </View>
      </View>

      <View style={styles.section}>
        <Text style={styles.sectionLabel}>NEAREST 24x7 SAFE HAVEN</Text>
        {havensLoading ? (
          <View style={styles.loadingRow}>
            <ActivityIndicator color="#2DD4BF" />
            <Text style={styles.helper}>Finding verified 24x7 safe havens nearby…</Text>
          </View>
        ) : !hasFix ? (
          <Text style={styles.helper}>
            Waiting for a validated GPS fix to locate nearby hospitals, police stations and
            24x7 fuel stations.
          </Text>
        ) : havensError ? (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>Safe-haven lookup issue: {havensError}</Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Retry safe haven lookup"
              testID="retry-safe-havens-button"
              onPress={() => setHavensRefreshKey((key) => key + 1)}
              style={({ pressed }) => [styles.smallButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.smallButtonText}>Retry Safe Haven Lookup</Text>
            </Pressable>
          </View>
        ) : !nearest ? (
          <Text style={styles.helper}>
            No verified 24x7 safe haven was found within 5 km. Call 112 directly in an emergency.
          </Text>
        ) : (
          <View style={styles.havenBox}>
            <View style={styles.havenHeaderRow}>
              <Text style={styles.havenName}>{nearest.name}</Text>
              <View
                style={[
                  styles.verifiedPill,
                  nearest.is_24x7_verified === false && styles.unverifiedPill,
                ]}
              >
                <Text
                  style={[
                    styles.verifiedPillText,
                    nearest.is_24x7_verified === false && styles.unverifiedPillText,
                  ]}
                >
                  {nearest.is_24x7_verified === false ? 'Verify 24x7' : '24x7 Verified'}
                </Text>
              </View>
            </View>
            <Text style={styles.havenMeta}>
              {nearest.category_label}
              {'  ·  '}
              {formatDistance(nearest)}
              {nearest.direction_label || nearest.direction
                ? `  ·  ${nearest.direction_label || nearest.direction}`
                : ''}
            </Text>
            {nearest.address ? <Text style={styles.helper}>{nearest.address}</Text> : null}
            {nearest.verification_status ? (
              <Text style={styles.helper}>{nearest.verification_status}</Text>
            ) : null}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Navigate to Safe Haven"
              testID="navigate-safe-haven-button"
              onPress={() => {
                void handleNavigateToSafeHaven(nearest);
              }}
              style={({ pressed }) => [styles.navButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.navButtonText}>Navigate to Safe Haven</Text>
            </Pressable>

            {additionalHavens.length > 0 ? (
              <View style={styles.additionalHavens}>
                {additionalHavens.map((haven, index) => (
                  <View key={`${haven.name}-${index}`} style={styles.additionalHavenRow}>
                    <View style={styles.additionalHavenText}>
                      <Text style={styles.additionalHavenName}>{haven.name}</Text>
                      <Text style={styles.helper}>
                        {haven.category_label} · {formatDistance(haven)}
                        {haven.direction_label || haven.direction
                          ? ` · ${haven.direction_label || haven.direction}`
                          : ''}
                      </Text>
                    </View>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`Navigate to ${haven.name}`}
                      onPress={() => {
                        void handleNavigateToSafeHaven(haven);
                      }}
                      style={({ pressed }) => [
                        styles.miniNavButton,
                        pressed && styles.buttonPressed,
                      ]}
                    >
                      <Text style={styles.miniNavButtonText}>Navigate</Text>
                    </Pressable>
                  </View>
                ))}
              </View>
            ) : null}
          </View>
        )}
        <Text style={styles.helplinesText}>
          Official helplines:{' '}
          {helplines.map((item) => `${item.number}${item.name ? ` ${item.name}` : ''}`).join(' · ')}
        </Text>
      </View>

      <View style={styles.divider} />

      <View style={styles.section}>
        <View style={styles.fareTitleRow}>
          <Text style={styles.sectionLabel}>LIVE FARE AUDIT</Text>
          <View style={styles.vehicleToggle}>
            {(['auto', 'cab'] as const).map((type) => {
              const active = vehicleType === type;
              return (
                <Pressable
                  key={type}
                  accessibilityRole="button"
                  accessibilityLabel={`Audit ${type} fare`}
                  onPress={() => setVehicleType(type)}
                  style={[styles.toggleButton, active && styles.toggleButtonActive]}
                >
                  <Text style={[styles.toggleText, active && styles.toggleTextActive]}>
                    {type === 'auto' ? 'Auto' : 'Cab'}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        {!tripId ? (
          <Text style={styles.helper}>
            Start an active trip to run the live traffic-aware fare audit.
          </Text>
        ) : fareLoading && !receipt ? (
          <View style={styles.loadingRow}>
            <ActivityIndicator color="#2DD4BF" />
            <Text style={styles.helper}>Computing tariff-grounded fare audit…</Text>
          </View>
        ) : fareError && !receipt ? (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>Fare audit issue: {fareError}</Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Retry fare audit"
              testID="retry-fare-audit-button"
              onPress={() => setFareRefreshKey((key) => key + 1)}
              style={({ pressed }) => [styles.smallButton, pressed && styles.buttonPressed]}
            >
              <Text style={styles.smallButtonText}>Retry Fare Audit</Text>
            </Pressable>
          </View>
        ) : receipt ? (
          <>
            <View
              style={[
                styles.verdictBox,
                verdictIsOvercharge ? styles.verdictOvercharge : styles.verdictFair,
              ]}
            >
              <Text
                style={[
                  styles.verdictText,
                  verdictIsOvercharge ? styles.verdictTextOvercharge : styles.verdictTextFair,
                ]}
              >
                {verdictLabel}
              </Text>
              <Text style={styles.verdictSubtext}>
                {receipt.route_audit?.classification_label ||
                  receipt.route_audit?.classification ||
                  'Route audit unavailable'}
                {'  ·  '}
                Expected {formatInr(receipt.fare_breakdown?.expected_fare_inr)} · Actual{' '}
                {formatInr(receipt.fare_breakdown?.actual_fare_inr)}
              </Text>
            </View>

            <View style={styles.metricsRow}>
              <View style={styles.metricBox}>
                <Text style={styles.metricLabel}>Distance inflation</Text>
                <Text style={styles.metricValue}>
                  {(receipt.route_audit?.distance_inflation_pct ?? 0).toFixed(1)}%
                </Text>
              </View>
              <View style={styles.metricBox}>
                <Text style={styles.metricLabel}>Overcharge</Text>
                <Text style={styles.metricValue}>
                  {formatInr(receipt.fare_breakdown?.overcharge_inr)}
                </Text>
              </View>
              <View style={styles.metricBox}>
                <Text style={styles.metricLabel}>Tariff</Text>
                <Text style={styles.metricValue}>
                  {(receipt.tariff?.vehicle_type || vehicleType).toUpperCase()}
                </Text>
              </View>
            </View>

            {receipt.route_audit?.explanation ? (
              <Text style={styles.helper}>{receipt.route_audit.explanation}</Text>
            ) : null}
            {receipt.tariff?.label ? (
              <Text style={styles.helper}>Tariff basis: {receipt.tariff.label}</Text>
            ) : null}

            <View style={styles.actionRow}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Refresh fare audit"
                testID="refresh-fare-audit-button"
                onPress={() => setFareRefreshKey((key) => key + 1)}
                style={({ pressed }) => [styles.secondaryButton, pressed && styles.buttonPressed]}
              >
                <Text style={styles.secondaryButtonText}>Refresh Audit</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Export Dispute Receipt"
                testID="export-dispute-receipt-button"
                onPress={() => setReceiptVisible(true)}
                style={({ pressed }) => [styles.exportButton, pressed && styles.buttonPressed]}
              >
                <Text style={styles.exportButtonText}>Export Dispute Receipt</Text>
              </Pressable>
            </View>
            {fareError ? <Text style={styles.errorText}>{fareError}</Text> : null}
            <Text style={styles.receiptMeta}>
              Receipt {receipt.receipt_id} · {receipt.receipt_type}
            </Text>
          </>
        ) : null}
      </View>

      <Modal
        visible={receiptVisible}
        animationType="slide"
        transparent
        onRequestClose={() => setReceiptVisible(false)}
      >
        <View style={styles.modalBackdrop}>
          <View style={styles.modalCard}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Dispute Receipt</Text>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Close dispute receipt"
                testID="close-dispute-receipt-button"
                onPress={() => setReceiptVisible(false)}
                style={({ pressed }) => [styles.closeButton, pressed && styles.buttonPressed]}
              >
                <Text style={styles.closeButtonText}>Close</Text>
              </Pressable>
            </View>
            <ScrollView contentContainerStyle={styles.modalContent}>
              {receipt ? (
                <>
                  <Text style={styles.receiptHeading}>
                    {receipt.verdict?.label || 'Trip Fare & Route Audit Receipt'}
                  </Text>
                  <Text style={styles.receiptLine}>Receipt ID: {receipt.receipt_id}</Text>
                  <Text style={styles.receiptLine}>
                    Generated: {receipt.generated_at}
                  </Text>
                  <Text style={styles.receiptLine}>
                    Trip: {receipt.trip?.trip_id || tripId || '—'}
                    {receipt.trip?.destination_label
                      ? ` → ${receipt.trip.destination_label}`
                      : ''}
                  </Text>
                  <Text style={styles.receiptLine}>
                    Planned distance:{' '}
                    {receipt.trip?.planned_distance_km !== undefined
                      ? `${receipt.trip.planned_distance_km.toFixed(2)} km`
                      : '—'}{' '}
                    · Actual distance:{' '}
                    {receipt.trip?.actual_distance_km !== undefined
                      ? `${receipt.trip.actual_distance_km.toFixed(2)} km`
                      : '—'}
                  </Text>
                  <Text style={styles.receiptLine}>
                    Route audit: {receipt.route_audit?.classification_label || '—'} (
                    {(receipt.route_audit?.distance_inflation_pct ?? 0).toFixed(1)}% distance
                    inflation, {(receipt.route_audit?.duration_increase_pct ?? 0).toFixed(1)}%
                    duration change)
                  </Text>
                  <Text style={styles.receiptLine}>
                    Expected fare: {formatInr(receipt.fare_breakdown?.expected_fare_inr)}
                  </Text>
                  <Text style={styles.receiptLine}>
                    Actual fare: {formatInr(receipt.fare_breakdown?.actual_fare_inr)}
                  </Text>
                  <Text style={styles.receiptLine}>
                    Overcharge: +{formatInr(receipt.fare_breakdown?.overcharge_inr)}
                  </Text>
                  {receipt.fare_breakdown?.expected?.formula ? (
                    <Text style={styles.receiptLine}>
                      Expected formula: {receipt.fare_breakdown.expected.formula}
                    </Text>
                  ) : null}
                  {receipt.fare_breakdown?.actual_route_tariff?.formula ? (
                    <Text style={styles.receiptLine}>
                      Actual-route formula: {receipt.fare_breakdown.actual_route_tariff.formula}
                    </Text>
                  ) : null}
                  {receipt.tariff?.label ? (
                    <Text style={styles.receiptLine}>Tariff: {receipt.tariff.label}</Text>
                  ) : null}
                  {receipt.tariff?.advisory_id ? (
                    <Text style={styles.receiptLine}>
                      Grounded advisory: {receipt.tariff.advisory_id}
                    </Text>
                  ) : null}
                  {receipt.verdict?.reasons && receipt.verdict.reasons.length > 0 ? (
                    <>
                      <Text style={styles.receiptSubheading}>Audit reasons</Text>
                      {receipt.verdict.reasons.map((reason, index) => (
                        <Text key={index} style={styles.receiptLine}>
                          • {reason}
                        </Text>
                      ))}
                    </>
                  ) : null}
                  {receipt.verdict?.passenger_actions && receipt.verdict.passenger_actions.length > 0 ? (
                    <>
                      <Text style={styles.receiptSubheading}>Passenger actions</Text>
                      {receipt.verdict.passenger_actions.map((action, index) => (
                        <Text key={index} style={styles.receiptLine}>
                          {index + 1}. {action}
                        </Text>
                      ))}
                    </>
                  ) : null}
                  <Text style={styles.receiptSubheading}>Tamper-evident integrity</Text>
                  <Text style={styles.receiptHash}>
                    SHA-256: {receipt.integrity?.canonical_payload_sha256 || '—'}
                  </Text>
                  <Text style={styles.receiptHash}>
                    HMAC-SHA256: {receipt.integrity?.signature_hmac_sha256 || '—'}
                  </Text>
                  {receipt.verdict?.disclaimer ? (
                    <Text style={styles.receiptDisclaimer}>{receipt.verdict.disclaimer}</Text>
                  ) : null}
                </>
              ) : (
                <Text style={styles.helper}>No fare audit receipt is available yet.</Text>
              )}
            </ScrollView>
            <View style={styles.modalFooter}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Share or export dispute receipt"
                testID="share-dispute-receipt-button"
                disabled={!receipt}
                onPress={() => {
                  void handleShareReceipt();
                }}
                style={({ pressed }) => [
                  styles.exportButton,
                  !receipt && styles.buttonDisabled,
                  pressed && styles.buttonPressed,
                ]}
              >
                <Text style={styles.exportButtonText}>Share / Export Receipt</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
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
    gap: 12,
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
  livePill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: '#1E6B62',
    backgroundColor: '#0B2F2C',
    paddingHorizontal: 9,
    paddingVertical: 4,
  },
  liveDot: {
    width: 7,
    height: 7,
    borderRadius: 999,
    backgroundColor: '#2DD4BF',
  },
  livePillText: {
    color: '#5EEAD4',
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 0.8,
  },
  section: {
    gap: 8,
  },
  sectionLabel: {
    color: '#5EEAD4',
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.1,
  },
  helper: {
    color: '#8FA9B5',
    fontSize: 12.5,
    lineHeight: 18,
  },
  loadingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  errorBox: {
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#7F1D2D',
    backgroundColor: '#3B141A',
    padding: 11,
    gap: 8,
  },
  errorText: {
    color: '#FCA5A5',
    fontSize: 12,
    lineHeight: 18,
  },
  smallButton: {
    alignSelf: 'flex-start',
    minHeight: 36,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  smallButtonText: {
    color: '#A5F3FC',
    fontSize: 12,
    fontWeight: '800',
  },
  havenBox: {
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#1C4656',
    backgroundColor: '#081824',
    padding: 13,
    gap: 7,
  },
  havenHeaderRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
  },
  havenName: {
    flex: 1,
    color: '#F1FBFF',
    fontSize: 15,
    fontWeight: '800',
  },
  verifiedPill: {
    borderRadius: 999,
    borderWidth: 1,
    borderColor: '#1E6B62',
    backgroundColor: '#0B2F2C',
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  unverifiedPill: {
    borderColor: '#8A5B16',
    backgroundColor: '#352410',
  },
  verifiedPillText: {
    color: '#5EEAD4',
    fontSize: 9.5,
    fontWeight: '800',
  },
  unverifiedPillText: {
    color: '#FBBF24',
  },
  havenMeta: {
    color: '#CBE8F2',
    fontSize: 12.5,
    fontWeight: '700',
  },
  navButton: {
    minHeight: 46,
    borderRadius: 12,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
    marginTop: 2,
  },
  navButtonText: {
    color: '#04202A',
    fontSize: 14,
    fontWeight: '800',
  },
  additionalHavens: {
    marginTop: 6,
    gap: 7,
  },
  additionalHavenRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    borderTopWidth: 1,
    borderTopColor: '#143242',
    paddingTop: 7,
  },
  additionalHavenText: {
    flex: 1,
    gap: 2,
  },
  additionalHavenName: {
    color: '#E9FAF7',
    fontSize: 12.5,
    fontWeight: '800',
  },
  miniNavButton: {
    minHeight: 34,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
  },
  miniNavButtonText: {
    color: '#A5F3FC',
    fontSize: 11.5,
    fontWeight: '800',
  },
  helplinesText: {
    color: '#7F9AA7',
    fontSize: 11,
    lineHeight: 16,
  },
  divider: {
    height: 1,
    backgroundColor: '#143242',
  },
  fareTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  vehicleToggle: {
    flexDirection: 'row',
    borderRadius: 9,
    borderWidth: 1,
    borderColor: '#1E4454',
    backgroundColor: '#081824',
    padding: 2,
    gap: 2,
  },
  toggleButton: {
    borderRadius: 7,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  toggleButtonActive: {
    backgroundColor: '#0E3A3A',
  },
  toggleText: {
    color: '#7F9AA7',
    fontSize: 11,
    fontWeight: '800',
  },
  toggleTextActive: {
    color: '#5EEAD4',
  },
  verdictBox: {
    borderRadius: 13,
    borderWidth: 1,
    padding: 12,
    gap: 4,
  },
  verdictFair: {
    borderColor: '#1E6B62',
    backgroundColor: '#0B2F2C',
  },
  verdictOvercharge: {
    borderColor: '#9A5B1A',
    backgroundColor: '#3A1F0B',
  },
  verdictText: {
    fontSize: 16,
    fontWeight: '900',
  },
  verdictTextFair: {
    color: '#5EEAD4',
  },
  verdictTextOvercharge: {
    color: '#FDBA74',
  },
  verdictSubtext: {
    color: '#C7DCE5',
    fontSize: 11.5,
    lineHeight: 16,
  },
  metricsRow: {
    flexDirection: 'row',
    gap: 8,
  },
  metricBox: {
    flex: 1,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#143242',
    backgroundColor: '#081824',
    padding: 9,
    gap: 3,
  },
  metricLabel: {
    color: '#7F9AA7',
    fontSize: 10,
  },
  metricValue: {
    color: '#E9FAF7',
    fontSize: 13,
    fontWeight: '800',
  },
  actionRow: {
    flexDirection: 'row',
    gap: 8,
  },
  secondaryButton: {
    flex: 1,
    minHeight: 42,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: '#286174',
    backgroundColor: '#0E2A38',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
  },
  secondaryButtonText: {
    color: '#A5F3FC',
    fontSize: 12,
    fontWeight: '800',
    textAlign: 'center',
  },
  exportButton: {
    flex: 1.25,
    minHeight: 42,
    borderRadius: 11,
    backgroundColor: '#2DD4BF',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
  },
  exportButtonText: {
    color: '#04202A',
    fontSize: 12,
    fontWeight: '800',
    textAlign: 'center',
  },
  buttonDisabled: {
    opacity: 0.45,
  },
  buttonPressed: {
    opacity: 0.8,
  },
  receiptMeta: {
    color: '#6F8A97',
    fontSize: 10.5,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: 'rgba(2, 10, 15, 0.86)',
    paddingTop: Platform.OS === 'android' ? 34 : 50,
    paddingHorizontal: 12,
    paddingBottom: 20,
  },
  modalCard: {
    flex: 1,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: '#1E4454',
    backgroundColor: '#07131C',
    overflow: 'hidden',
  },
  modalHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 13,
    borderBottomWidth: 1,
    borderBottomColor: '#143242',
  },
  modalTitle: {
    color: '#F1FBFF',
    fontSize: 17,
    fontWeight: '800',
  },
  closeButton: {
    minHeight: 34,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: '#244453',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  closeButtonText: {
    color: '#C7DCE5',
    fontSize: 12,
    fontWeight: '700',
  },
  modalContent: {
    padding: 16,
    gap: 8,
    paddingBottom: 24,
  },
  receiptHeading: {
    color: '#5EEAD4',
    fontSize: 18,
    fontWeight: '900',
    marginBottom: 4,
  },
  receiptSubheading: {
    color: '#D9F7F2',
    fontSize: 13,
    fontWeight: '800',
    marginTop: 10,
  },
  receiptLine: {
    color: '#B9D6E2',
    fontSize: 12,
    lineHeight: 18,
  },
  receiptHash: {
    color: '#7F9AA7',
    fontSize: 10,
    lineHeight: 15,
  },
  receiptDisclaimer: {
    marginTop: 10,
    color: '#C7B28E',
    fontSize: 11.5,
    lineHeight: 17,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#3A2A16',
    backgroundColor: '#1B160D',
    padding: 11,
  },
  modalFooter: {
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: '#143242',
  },
});
