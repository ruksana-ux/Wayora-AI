"""Traffic-aware fare auditor and tamper-evident trip receipt generator.

The tariff reference cards in this module are grounded in the local transit
knowledge base (``backend/data/transit_advisories.json`` via ``app.rag``):

* Bengaluru auto-rickshaw meter fare (Karnataka notification effective
  1 August 2025): Rs 36 for the first 2 km, Rs 18/km after that, 1.5x night
  multiplier between 10:00 PM and 5:00 AM IST.
* Karnataka uniform city cab/taxi reference (2025-26): Rs 100 for the first
  4 km + Rs 24/km for cars up to Rs 10 lakh; Rs 115 for the first 4 km +
  Rs 28/km for cars between Rs 10-15 lakh. Tolls/parking/airport fees are
  extra, itemised and receipt-backed. The cab card notes a reported night
  surcharge and waiting charge after the first 5 minutes, but does not fix
  a night multiplier, so no automatic cab night multiplier is invented here.

The auditor separates legitimate traffic/roadblock delays (high duration
increase with minimal extra distance, or a documented diversion) from
commercial fare-padding detours (distance inflation above 18% without any
traffic or roadblock justification). It never declares criminal intent; the
receipt is a structured, explainable signal for a passenger dispute.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import settings
from .rag import get_advisory_by_id, knowledge_base_info, retrieve_advisories

IST = timezone(timedelta(hours=5, minutes=30))

DETOUR_INFLATION_THRESHOLD_PCT = 18.0
TRAFFIC_DURATION_INCREASE_THRESHOLD_PCT = 25.0
TRAFFIC_CONGESTION_JUSTIFICATION_RATIO = 1.25
OVERCHARGE_TOLERANCE_INR = 0.01

NIGHT_START_HOUR = 22
NIGHT_END_HOUR = 5

# Reference waiting-charge planning assumptions. The public tariff cards in
# transit_advisories.json do not publish a rupee-per-minute waiting rate, so
# both cards carry a clearly labelled reference assumption that can be
# verified against the vehicle's official meter card. Tolls/fees are always
# passed through itemised and are never multiplied by the night surcharge.
TARIFF_CARDS: dict[str, dict[str, Any]] = {
    "auto": {
        "vehicle_type": "auto",
        "label": "Bengaluru auto-rickshaw meter fare (Karnataka, effective 1 August 2025)",
        "jurisdiction": "Karnataka / Bengaluru, India",
        "advisory_id": "ka-bengaluru-auto-fare-card",
        "base_fare_inr": 36.0,
        "base_distance_m": 2000.0,
        "per_km_inr": 18.0,
        "night_multiplier": 1.5,
        "night_window_start_hour": NIGHT_START_HOUR,
        "night_window_end_hour": NIGHT_END_HOUR,
        "night_surcharge_note": "1.5x meter fare between 10:00 PM and 5:00 AM IST (about Rs 54 minimum / Rs 27 per km after 2 km at night).",
        "waiting_free_minutes": 0.0,
        "waiting_charge_per_min_inr": 1.0,
        "waiting_note": "Reference planning assumption: the auto fare card does not fix a waiting rate; waiting charges apply only when shown on the official meter card.",
    },
    "cab": {
        "vehicle_type": "cab",
        "label": "Karnataka city cab/taxi reference (cars up to Rs 10 lakh, 2025-26)",
        "jurisdiction": "Karnataka / Bengaluru, India",
        "advisory_id": "ka-bengaluru-cab-fare-card",
        "base_fare_inr": 100.0,
        "base_distance_m": 4000.0,
        "per_km_inr": 24.0,
        "night_multiplier": 1.0,
        "night_window_start_hour": NIGHT_START_HOUR,
        "night_window_end_hour": NIGHT_END_HOUR,
        "night_surcharge_note": "The reference cab card notes a reported night surcharge for late-night trips but does not fix a multiplier; confirm the operator's in-app fare breakup. No automatic multiplier is applied.",
        "waiting_free_minutes": 5.0,
        "waiting_charge_per_min_inr": 2.0,
        "waiting_note": "Reference planning assumption after the first 5 free minutes noted in the cab card; confirm the in-app breakup.",
    },
    "cab_premium": {
        "vehicle_type": "cab_premium",
        "label": "Karnataka city cab/taxi reference (cars Rs 10-15 lakh, 2025-26)",
        "jurisdiction": "Karnataka / Bengaluru, India",
        "advisory_id": "ka-bengaluru-cab-fare-card",
        "base_fare_inr": 115.0,
        "base_distance_m": 4000.0,
        "per_km_inr": 28.0,
        "night_multiplier": 1.0,
        "night_window_start_hour": NIGHT_START_HOUR,
        "night_window_end_hour": NIGHT_END_HOUR,
        "night_surcharge_note": "The reference cab card notes a reported night surcharge for late-night trips but does not fix a multiplier; confirm the operator's in-app fare breakup. No automatic multiplier is applied.",
        "waiting_free_minutes": 5.0,
        "waiting_charge_per_min_inr": 2.0,
        "waiting_note": "Reference planning assumption after the first 5 free minutes noted in the cab card; confirm the in-app breakup.",
    },
}

_VEHICLE_ALIASES = {
    "auto": "auto",
    "auto-rickshaw": "auto",
    "autorickshaw": "auto",
    "rickshaw": "auto",
    "three-wheeler": "auto",
    "cab": "cab",
    "taxi": "cab",
    "ola": "cab",
    "uber": "cab",
    "cab_standard": "cab",
    "standard_cab": "cab",
    "cab_premium": "cab_premium",
    "premium": "cab_premium",
    "premium_cab": "cab_premium",
    "cab_10_15_lakh": "cab_premium",
}

CLASSIFICATION_LABELS = {
    "fair_route": "Fair route",
    "legitimate_traffic_delay": "Legitimate traffic/roadblock delay",
    "commercial_fare_padding_detour": "Commercial fare-padding detour",
}

PASSENGER_ACTIONS = [
    "Ask for an itemised receipt or in-app fare breakup and verify the meter card.",
    "Note the vehicle registration and the planned vs actual route.",
    "Share the live trip or this audit receipt with a trusted contact.",
    "Report suspected overcharging to the state transport authority; call 112 if you feel unsafe.",
]


def normalize_vehicle_type(vehicle_type: str | None) -> str:
    key = (vehicle_type or "auto").strip().lower().replace(" ", "_")
    canonical = _VEHICLE_ALIASES.get(key)
    if not canonical:
        raise ValueError(
            f"Unsupported vehicle_type '{vehicle_type}'. Use one of: auto, cab, cab_premium."
        )
    return canonical


def get_tariff_card(vehicle_type: str | None = "auto") -> dict[str, Any]:
    return dict(TARIFF_CARDS[normalize_vehicle_type(vehicle_type)])


def is_night_hour(hour: int) -> bool:
    """Return True when a 24-hour IST hour falls in the 10:00 PM-5:00 AM window."""
    local_hour = int(hour) % 24
    return local_hour >= NIGHT_START_HOUR or local_hour < NIGHT_END_HOUR


def current_ist_hour(at_time: datetime | None = None) -> int:
    moment = at_time or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).hour


def _round_inr(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def format_inr(value: float) -> str:
    amount = _round_inr(value)
    if abs(amount - round(amount)) < 0.005:
        return str(int(round(amount)))
    return f"{amount:.2f}"


def compute_tariff_fare(
    card: dict[str, Any],
    distance_m: float,
    hour_ist: int,
    *,
    waiting_minutes: float = 0.0,
    tolls_and_fees_inr: float = 0.0,
) -> dict[str, Any]:
    """Compute an exact itemised tariff breakdown for a distance and hour."""
    if distance_m < 0:
        raise ValueError("distance_m must be non-negative")
    if waiting_minutes < 0:
        raise ValueError("waiting_minutes must be non-negative")
    if tolls_and_fees_inr < 0:
        raise ValueError("tolls_and_fees_inr must be non-negative")

    distance_km = distance_m / 1000.0
    base_distance_km = card["base_distance_m"] / 1000.0
    extra_km = max(0.0, distance_km - base_distance_km)
    distance_charge = extra_km * card["per_km_inr"]
    meter_fare = card["base_fare_inr"] + distance_charge
    night_active = is_night_hour(hour_ist)
    night_multiplier = card["night_multiplier"] if night_active else 1.0
    fare_after_night = meter_fare * night_multiplier
    night_surcharge = fare_after_night - meter_fare

    free_waiting = float(card.get("waiting_free_minutes", 0.0))
    billable_waiting = max(0.0, waiting_minutes - free_waiting)
    waiting_rate = float(card.get("waiting_charge_per_min_inr", 0.0))
    waiting_charge = billable_waiting * waiting_rate
    tolls = float(tolls_and_fees_inr)
    total = fare_after_night + waiting_charge + tolls

    return {
        "distance_m": round(distance_m, 1),
        "distance_km": round(distance_km, 3),
        "base_fare_inr": _round_inr(card["base_fare_inr"]),
        "base_distance_km": round(base_distance_km, 3),
        "chargeable_extra_km": round(extra_km, 3),
        "per_km_inr": _round_inr(card["per_km_inr"]),
        "distance_charge_inr": _round_inr(distance_charge),
        "meter_fare_inr": _round_inr(meter_fare),
        "night_window_active": night_active,
        "night_multiplier": night_multiplier,
        "night_surcharge_inr": _round_inr(night_surcharge),
        "fare_after_night_inr": _round_inr(fare_after_night),
        "waiting_minutes": round(waiting_minutes, 2),
        "waiting_free_minutes": round(free_waiting, 2),
        "billable_waiting_minutes": round(billable_waiting, 2),
        "waiting_charge_per_min_inr": _round_inr(waiting_rate),
        "waiting_charge_inr": _round_inr(waiting_charge),
        "tolls_and_fees_inr": _round_inr(tolls),
        "total_inr": _round_inr(total),
    }


def classify_route_detour(
    *,
    planned_distance_m: float,
    actual_distance_m: float,
    planned_duration_s: float,
    actual_duration_s: float,
    traffic_congestion_ratio: float | None = None,
    documented_diversion: bool = False,
    threshold_pct: float = DETOUR_INFLATION_THRESHOLD_PCT,
) -> dict[str, Any]:
    """Classify a route as fair, traffic-justified or commercial fare padding.

    * Distance inflation above ``threshold_pct`` (default 18%) *without* traffic
      or roadblock justification is classified as a commercial fare-padding
      detour.
    * A high duration increase (>= 25%) with little or no extra distance is a
      legitimate traffic delay, as is a documented roadblock/diversion.
    * A high live/simulated congestion ratio (>= 1.25) or documented diversion
      justifies extra distance so it is not mislabelled as fare padding.
    """
    planned_distance_m = max(0.0, float(planned_distance_m or 0.0))
    actual_distance_m = max(0.0, float(actual_distance_m or 0.0))
    planned_duration_s = max(0.0, float(planned_duration_s or 0.0))
    actual_duration_s = max(0.0, float(actual_duration_s or 0.0))

    if planned_distance_m > 0:
        inflation_pct = ((actual_distance_m - planned_distance_m) / planned_distance_m) * 100.0
    else:
        inflation_pct = 0.0 if actual_distance_m <= 0 else 100.0
    extra_distance_m = max(0.0, actual_distance_m - planned_distance_m)

    if planned_duration_s > 0:
        duration_increase_pct = ((actual_duration_s - planned_duration_s) / planned_duration_s) * 100.0
        duration_ratio = actual_duration_s / planned_duration_s
    else:
        duration_increase_pct = 0.0
        duration_ratio = 1.0

    supplied_ratio = float(traffic_congestion_ratio) if traffic_congestion_ratio is not None else 1.0
    supplied_ratio = max(1.0, supplied_ratio)
    effective_congestion_ratio = max(1.0, duration_ratio, supplied_ratio)
    duration_increase_high = (
        duration_increase_pct >= TRAFFIC_DURATION_INCREASE_THRESHOLD_PCT
        or effective_congestion_ratio >= TRAFFIC_CONGESTION_JUSTIFICATION_RATIO
    )
    inflation_above_threshold = inflation_pct > float(threshold_pct)
    traffic_ratio_high = effective_congestion_ratio >= TRAFFIC_CONGESTION_JUSTIFICATION_RATIO

    if documented_diversion:
        traffic_justification = "documented_diversion"
    elif duration_increase_high and traffic_ratio_high:
        traffic_justification = "traffic_congestion"
    else:
        traffic_justification = "none"

    if inflation_above_threshold:
        if documented_diversion:
            classification = "legitimate_traffic_delay"
            explanation = (
                f"Distance was {inflation_pct:.1f}% above the planned route, but a documented "
                "roadblock/diversion justifies the extra distance; this is not flagged as fare padding."
            )
        elif traffic_justification == "traffic_congestion":
            classification = "legitimate_traffic_delay"
            explanation = (
                f"Distance was {inflation_pct:.1f}% above the planned route with a traffic congestion "
                f"ratio of {effective_congestion_ratio:.2f}x (duration +{duration_increase_pct:.1f}%); "
                "the detour has traffic justification and is not flagged as commercial fare padding."
            )
        else:
            classification = "commercial_fare_padding_detour"
            explanation = (
                f"Distance was {inflation_pct:.1f}% above the planned route (threshold {threshold_pct:.0f}%) "
                "without documented traffic congestion or a roadblock/diversion. This matches the "
                "commercial fare-padding detour pattern."
            )
    elif documented_diversion or (duration_increase_high and traffic_ratio_high):
        classification = "legitimate_traffic_delay"
        if documented_diversion:
            explanation = (
                f"A documented roadblock/diversion explains the trip (distance {inflation_pct:+.1f}% vs planned, "
                f"duration {duration_increase_pct:+.1f}% vs planned)."
            )
        else:
            explanation = (
                f"High duration increase (+{duration_increase_pct:.1f}%, congestion ratio "
                f"{effective_congestion_ratio:.2f}x) with only {inflation_pct:.1f}% extra distance is "
                "consistent with traffic congestion, not a commercial detour."
            )
    else:
        classification = "fair_route"
        explanation = (
            f"Distance inflation is {inflation_pct:.1f}% (threshold {threshold_pct:.0f}%) and no "
            "unjustified fare-padding detour signal was detected."
        )

    return {
        "classification": classification,
        "classification_label": CLASSIFICATION_LABELS[classification],
        "is_potential_fare_padding": classification == "commercial_fare_padding_detour",
        "threshold_pct": float(threshold_pct),
        "planned_distance_m": round(planned_distance_m, 1),
        "actual_distance_m": round(actual_distance_m, 1),
        "extra_distance_m": round(extra_distance_m, 1),
        "distance_inflation_pct": round(inflation_pct, 2),
        "distance_inflation_above_threshold": inflation_above_threshold,
        "planned_duration_s": round(planned_duration_s, 1),
        "actual_duration_s": round(actual_duration_s, 1),
        "duration_increase_pct": round(duration_increase_pct, 2),
        "traffic_congestion_ratio": round(effective_congestion_ratio, 2),
        "high_duration_increase": duration_increase_high,
        "duration_increase_threshold_pct": TRAFFIC_DURATION_INCREASE_THRESHOLD_PCT,
        "congestion_ratio_threshold": TRAFFIC_CONGESTION_JUSTIFICATION_RATIO,
        "documented_diversion": bool(documented_diversion),
        "traffic_justification": traffic_justification,
        "explanation": explanation,
        "signals": [
            f"distance_inflation_pct={inflation_pct:.2f}",
            f"extra_distance_m={extra_distance_m:.1f}",
            f"duration_increase_pct={duration_increase_pct:.2f}",
            f"traffic_congestion_ratio={effective_congestion_ratio:.2f}",
            f"documented_diversion={str(bool(documented_diversion)).lower()}",
        ],
    }


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def compute_receipt_integrity(receipt: dict[str, Any]) -> dict[str, Any]:
    """Compute a SHA-256 digest and HMAC signature over every field except integrity."""
    body = {key: value for key, value in receipt.items() if key != "integrity"}
    canonical = _canonical_json(body)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    signature = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {
        "algorithm": "SHA-256+HMAC-SHA256",
        "canonical_payload_sha256": digest,
        "signature_hmac_sha256": signature,
        "signed_fields": "every top-level receipt field except integrity; canonical JSON with sorted keys",
        "tamper_evident": True,
    }


def verify_receipt_integrity(receipt: dict[str, Any]) -> bool:
    integrity = receipt.get("integrity")
    if not isinstance(integrity, dict):
        return False
    expected = compute_receipt_integrity(receipt)
    return hmac.compare_digest(
        str(integrity.get("canonical_payload_sha256", "")),
        str(expected["canonical_payload_sha256"]),
    ) and hmac.compare_digest(
        str(integrity.get("signature_hmac_sha256", "")),
        str(expected["signature_hmac_sha256"]),
    )


def _grounding_bundle(card: dict[str, Any], hour_ist: int) -> dict[str, Any]:
    card_advisory = get_advisory_by_id(card["advisory_id"]) or {}
    query = (
        f"Bengaluru {card['vehicle_type']} fare overcharge detour night surcharge "
        f"{'auto rickshaw' if card['vehicle_type'] == 'auto' else 'cab taxi'}"
    )
    retrieved = retrieve_advisories(
        query,
        city="Bengaluru",
        hour=hour_ist,
        anomaly_type="fare_overcharge",
        top_k=2,
    )
    citations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for doc in [card_advisory, *retrieved]:
        doc_id = str(doc.get("id") or "")
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        citations.append(
            {
                "id": doc_id,
                "title": doc.get("title"),
                "category": doc.get("category"),
                "score": doc.get("score"),
                "summary": doc.get("summary", ""),
                "rules": doc.get("rules", []),
                "sources": doc.get("sources", []),
                "verification_note": doc.get("verification_note", ""),
            }
        )
    return {
        "engine": knowledge_base_info().get("engine"),
        "requires_external_api": False,
        "source_file": "backend/data/transit_advisories.json",
        "primary_advisory_id": card["advisory_id"],
        "citations": citations,
        "verification_note": card_advisory.get(
            "verification_note",
            "Fare notifications are revised periodically; verify the official meter card or in-app breakup.",
        ),
    }


def build_fare_audit_receipt(
    *,
    trip_id: str,
    planned_distance_m: float,
    planned_duration_s: float,
    vehicle_type: str = "auto",
    actual_distance_m: float | None = None,
    actual_duration_s: float | None = None,
    actual_fare_inr: float | None = None,
    traffic_congestion_ratio: float | None = None,
    documented_diversion: bool = False,
    waiting_minutes: float = 0.0,
    tolls_and_fees_inr: float = 0.0,
    hour_ist: int | None = None,
    destination_label: str | None = None,
    origin: dict[str, float] | None = None,
    destination: dict[str, float] | None = None,
    trip_status: str | None = None,
    distance_source: str | None = None,
    duration_source: str | None = None,
    telemetry_point_count: int = 0,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the structured Trip Fare & Route Audit Receipt."""
    card = get_tariff_card(vehicle_type)
    moment = generated_at or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    resolved_hour = current_ist_hour(moment) if hour_ist is None else int(hour_ist) % 24

    if planned_distance_m < 0:
        raise ValueError("planned_distance_m must be non-negative")
    if actual_distance_m is not None and actual_distance_m < 0:
        raise ValueError("actual_distance_m must be non-negative")
    if actual_duration_s is not None and actual_duration_s < 0:
        raise ValueError("actual_duration_s must be non-negative")
    if actual_fare_inr is not None and actual_fare_inr < 0:
        raise ValueError("actual_fare_inr must be non-negative")
    if traffic_congestion_ratio is not None and traffic_congestion_ratio < 1.0:
        raise ValueError("traffic_congestion_ratio must be >= 1.0 (actual duration / free-flow duration)")

    resolved_actual_distance = (
        float(actual_distance_m) if actual_distance_m is not None else float(planned_distance_m)
    )
    if distance_source is None:
        distance_source = "request_override" if actual_distance_m is not None else "planned_route_fallback"

    if actual_duration_s is not None:
        resolved_actual_duration = float(actual_duration_s)
        if duration_source is None:
            duration_source = "request_override"
    elif traffic_congestion_ratio is not None:
        resolved_actual_duration = float(planned_duration_s) * float(traffic_congestion_ratio)
        if duration_source is None:
            duration_source = "traffic_ratio_estimate"
    else:
        resolved_actual_duration = float(planned_duration_s)
        if duration_source is None:
            duration_source = "planned_route_fallback"

    planned_breakdown = compute_tariff_fare(
        card,
        float(planned_distance_m),
        resolved_hour,
        waiting_minutes=waiting_minutes,
        tolls_and_fees_inr=tolls_and_fees_inr,
    )
    actual_route_breakdown = compute_tariff_fare(
        card,
        resolved_actual_distance,
        resolved_hour,
        waiting_minutes=waiting_minutes,
        tolls_and_fees_inr=tolls_and_fees_inr,
    )
    route_audit = classify_route_detour(
        planned_distance_m=planned_distance_m,
        actual_distance_m=resolved_actual_distance,
        planned_duration_s=planned_duration_s,
        actual_duration_s=resolved_actual_duration,
        traffic_congestion_ratio=traffic_congestion_ratio,
        documented_diversion=documented_diversion,
    )

    expected_fare = planned_breakdown["total_inr"]
    actual_route_tariff = actual_route_breakdown["total_inr"]
    if actual_fare_inr is not None:
        actual_fare = _round_inr(actual_fare_inr)
        actual_fare_source = "reported_actual_fare"
    else:
        actual_fare = actual_route_tariff
        actual_fare_source = "estimated_from_actual_distance"

    fare_difference = _round_inr(actual_fare - expected_fare)
    overcharge = _round_inr(max(0.0, actual_fare - expected_fare))
    tariff_excess = _round_inr(max(0.0, actual_fare - actual_route_tariff))

    fare_padding_detour = route_audit["classification"] == "commercial_fare_padding_detour"
    traffic_justified = route_audit["classification"] == "legitimate_traffic_delay"
    reported_fare_excess = actual_fare_inr is not None and overcharge > OVERCHARGE_TOLERANCE_INR
    is_potential_overcharge = (
        fare_padding_detour
        or tariff_excess > OVERCHARGE_TOLERANCE_INR
        or (reported_fare_excess and not traffic_justified)
    )

    reasons: list[str] = [route_audit["explanation"]]
    if fare_padding_detour:
        reasons.append(
            f"Route distance inflated by {route_audit['distance_inflation_pct']:.1f}% without traffic/roadblock justification."
        )
    if tariff_excess > OVERCHARGE_TOLERANCE_INR:
        reasons.append(
            f"Reported fare is Rs {format_inr(tariff_excess)} above the reference tariff for the distance actually travelled."
        )
    if traffic_justified:
        reasons.append(
            "Traffic congestion or a documented diversion explains the longer duration/distance; delay is not treated as fare padding."
        )

    if is_potential_overcharge:
        verdict_status = "potential_overcharge"
        verdict_label = f"Potential Overcharge: +₹{format_inr(overcharge)}"
    else:
        verdict_status = "fair_route"
        verdict_label = "Fair Route"

    grounding = _grounding_bundle(card, resolved_hour)
    card_rules = next(
        (c.get("rules", []) for c in grounding["citations"] if c["id"] == card["advisory_id"]),
        [],
    )
    card_sources = next(
        (c.get("sources", []) for c in grounding["citations"] if c["id"] == card["advisory_id"]),
        [],
    )
    night_window_text = "10:00 PM-5:00 AM IST"
    tariff_payload = {
        "vehicle_type": card["vehicle_type"],
        "label": card["label"],
        "jurisdiction": card["jurisdiction"],
        "currency": "INR",
        "currency_symbol": "₹",
        "base_fare_inr": _round_inr(card["base_fare_inr"]),
        "base_distance_m": _round_inr(card["base_distance_m"]),
        "per_km_inr": _round_inr(card["per_km_inr"]),
        "night_surcharge": {
            "window": night_window_text,
            "window_start_hour_ist": card["night_window_start_hour"],
            "window_end_hour_ist": card["night_window_end_hour"],
            "hour_ist": resolved_hour,
            "is_night": is_night_hour(resolved_hour),
            "multiplier": card["night_multiplier"] if is_night_hour(resolved_hour) else 1.0,
            "configured_multiplier": card["night_multiplier"],
            "note": card["night_surcharge_note"],
        },
        "waiting": {
            "minutes": planned_breakdown["waiting_minutes"],
            "free_minutes": card["waiting_free_minutes"],
            "charge_per_min_inr": card["waiting_charge_per_min_inr"],
            "charged_inr": planned_breakdown["waiting_charge_inr"],
            "note": card["waiting_note"],
        },
        "tolls_and_fees_inr": _round_inr(tolls_and_fees_inr),
        "tolls_policy": "Tolls, parking and airport entry/exit fees are extra only when itemised and receipt-backed; they are never multiplied by the night surcharge.",
        "advisory_id": card["advisory_id"],
        "rules": card_rules,
        "sources": card_sources,
        "grounding": grounding,
    }

    fare_breakdown = {
        "expected": {
            **planned_breakdown,
            "total_inr": expected_fare,
        },
        "actual_route_tariff": {
            **actual_route_breakdown,
            "total_inr": actual_route_tariff,
        },
        "actual": {
            "distance_m": round(resolved_actual_distance, 1),
            "duration_s": round(resolved_actual_duration, 1),
            "fare_inr": actual_fare,
            "source": actual_fare_source,
        },
        "expected_fare_inr": expected_fare,
        "actual_fare_inr": actual_fare,
        "actual_route_tariff_inr": actual_route_tariff,
        "fare_difference_inr": fare_difference,
        "overcharge_inr": overcharge,
        "overcharge_display": f"+₹{format_inr(overcharge)}",
        "overcharge_formula": "max(0, actual_fare_inr - expected_fare_inr), rounded to paise",
        "tariff_excess_inr": tariff_excess,
        "currency": "INR",
        "currency_symbol": "₹",
    }

    def _formula_text(breakdown: dict[str, Any]) -> str:
        return (
            f"₹{format_inr(breakdown['base_fare_inr'])} base for first "
            f"{format_inr(breakdown['base_distance_km'])} km + ₹{format_inr(breakdown['per_km_inr'])}/km × "
            f"{breakdown['chargeable_extra_km']:.3f} extra km = ₹{format_inr(breakdown['meter_fare_inr'])}; "
            f"night ×{breakdown['night_multiplier']} = ₹{format_inr(breakdown['fare_after_night_inr'])}; "
            f"waiting {format_inr(breakdown['billable_waiting_minutes'])} min × ₹{format_inr(breakdown['waiting_charge_per_min_inr'])} = "
            f"₹{format_inr(breakdown['waiting_charge_inr'])}; tolls/fees = ₹{format_inr(breakdown['tolls_and_fees_inr'])}; "
            f"total = ₹{format_inr(breakdown['total_inr'])}"
        )

    fare_breakdown["expected"]["formula"] = _formula_text(planned_breakdown)
    fare_breakdown["actual_route_tariff"]["formula"] = _formula_text(actual_route_breakdown)

    generated_iso = moment.isoformat()
    receipt_seed = _canonical_json(
        {
            "trip_id": trip_id,
            "generated_at": generated_iso,
            "planned_distance_m": round(float(planned_distance_m), 1),
            "actual_distance_m": round(resolved_actual_distance, 1),
            "actual_fare_inr": actual_fare,
            "vehicle_type": card["vehicle_type"],
        }
    )
    receipt_id = "WFAR-" + hashlib.sha256(receipt_seed.encode("utf-8")).hexdigest()[:16].upper()

    receipt: dict[str, Any] = {
        "receipt_type": "Trip Fare & Route Audit Receipt",
        "receipt_version": "1.0",
        "receipt_id": receipt_id,
        "generated_at": generated_iso,
        "currency": "INR",
        "currency_symbol": "₹",
        "trip": {
            "trip_id": trip_id,
            "status": trip_status,
            "destination_label": destination_label,
            "origin": origin,
            "destination": destination,
            "planned_distance_m": round(float(planned_distance_m), 1),
            "planned_distance_km": round(float(planned_distance_m) / 1000.0, 3),
            "planned_duration_s": round(float(planned_duration_s), 1),
            "actual_distance_m": round(resolved_actual_distance, 1),
            "actual_distance_km": round(resolved_actual_distance / 1000.0, 3),
            "actual_duration_s": round(resolved_actual_duration, 1),
            "distance_source": distance_source,
            "duration_source": duration_source,
            "telemetry_point_count": telemetry_point_count,
        },
        "tariff": tariff_payload,
        "route_audit": route_audit,
        "fare_breakdown": fare_breakdown,
        "verdict": {
            "status": verdict_status,
            "label": verdict_label,
            "is_potential_overcharge": is_potential_overcharge,
            "is_potential_fare_padding_detour": fare_padding_detour,
            "traffic_or_roadblock_justified": traffic_justified,
            "reasons": reasons,
            "passenger_actions": list(PASSENGER_ACTIONS),
            "disclaimer": (
                "This receipt is an explainable passenger audit aid, not proof of criminal intent or a legal finding. "
                "Fare cards and surcharge rules can be revised; verify the official meter card, in-app fare breakup or "
                "latest government notification. Traffic congestion, road closures and diversions can legitimately "
                "increase duration and distance. Call 112 directly in an emergency."
            ),
        },
    }
    receipt["integrity"] = compute_receipt_integrity(receipt)
    return receipt
