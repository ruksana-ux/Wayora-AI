"""Lightweight, self-contained kinematic anomaly detection for Wayora AI.

The detector is intentionally dependency-free (pure Python standard library) so
it can run inside slim containers and edge deployments without NumPy or
scikit-learn. It combines:

1. A deterministic statistical kinematic score over explainable features:
   - speed variance (erratic acceleration / braking)
   - sudden heading reversals (U-turns / circling)
   - stop-duration spikes (unscheduled stationary periods)
   - time-of-day risk weighting (night travel risk in IST)
   - detour progression rate (sustained off-route movement / route padding)
2. A compact Isolation Forest trained on a fixed synthetic baseline of normal
   transit kinematics. The forest is deterministic (fixed RNG seed) and small
   enough to initialize in milliseconds.

The ML score is advisory only. ``risk.py`` keeps the deterministic Haversine
corridor rules as a non-negotiable safety floor via
``max(deterministic_score, hybrid_score)``.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Iterable, Mapping, Sequence

from .config import settings
from .geo import haversine_m
from .schemas import Coordinate

IST = timezone(timedelta(hours=5, minutes=30))

FEATURE_KEYS = (
    "speed_variance",
    "heading_reversal_rate",
    "stop_duration_spike",
    "night_risk_weight",
    "detour_progression_rate",
)

STAT_WEIGHTS = {
    "speed_variance": 0.20,
    "heading_reversal_rate": 0.18,
    "stop_duration_spike": 0.20,
    "night_risk_weight": 0.12,
    "detour_progression_rate": 0.30,
}

FEATURE_LABELS = {
    "speed_variance": "Erratic speed variance / acceleration pattern",
    "heading_reversal_rate": "Sudden heading reversals (possible U-turn or circling)",
    "stop_duration_spike": "Unusual stop-duration spike",
    "night_risk_weight": "Time-of-day risk weighting (night travel in IST)",
    "detour_progression_rate": "Detour progression rate (sustained off-route movement)",
    "isolation_forest": "Isolation Forest multivariate isolation score",
}


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def _as_aware_utc(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            value = datetime.now(timezone.utc)
    if not isinstance(value, datetime):
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def hour_in_ist(value: datetime | None = None) -> int:
    """Return the local hour (0-23) in India Standard Time."""
    dt = _as_aware_utc(value) if value is not None else datetime.now(timezone.utc)
    return dt.astimezone(IST).hour


def night_risk_weight_for_hour(hour: int) -> float:
    """Contextual risk weighting by local hour (IST).

    Late-night travel (22:00-04:59) carries the highest risk weight; late
    evening and early morning carry moderate weight. This is a context signal,
    never a standalone accusation.
    """
    hour = int(hour) % 24
    if hour >= 22 or hour < 5:
        return 1.0
    if hour in (20, 21, 5):
        return 0.55
    if hour in (18, 19, 6):
        return 0.25
    return 0.0


def _angular_difference(a: float, b: float) -> float:
    return abs(((b - a + 180.0) % 360.0) - 180.0)


def extract_kinematic_features(
    history: Sequence[Mapping[str, Any]] | Iterable[Mapping[str, Any]] | None,
    *,
    deviation_m: float = 0.0,
    consecutive_deviations: int = 0,
    stopped_seconds: float = 0.0,
    actual_distance_m: float = 0.0,
    planned_distance_m: float = 0.0,
    now: datetime | None = None,
    hour: int | None = None,
) -> dict[str, Any]:
    """Extract normalized (0..1) kinematic features from recent trip history.

    ``history`` items are mappings produced by the telemetry pipeline and may
    include ``lat``, ``lng``, ``speed_mps``, ``heading``, ``recorded_at`` and
    ``deviation_m``. Missing values are handled defensively.
    """
    samples = [dict(item) for item in (history or []) if isinstance(item, Mapping)]

    # 1) Speed variance -----------------------------------------------------
    speeds = [float(s["speed_mps"]) for s in samples if s.get("speed_mps") is not None]
    speed_std = 0.0
    speed_cv = 0.0
    speed_variance_score = 0.0
    if len(speeds) >= 2:
        mean_speed = sum(speeds) / len(speeds)
        speed_std = math.sqrt(sum((v - mean_speed) ** 2 for v in speeds) / len(speeds))
        speed_cv = speed_std / max(mean_speed, 1.0)
        std_score = _clamp((speed_std - 0.75) / 4.0)
        cv_score = _clamp((speed_cv - 0.15) / 0.75)
        speed_variance_score = _clamp(0.6 * std_score + 0.4 * cv_score)

    # 2) Sudden heading reversals ------------------------------------------
    headings = [float(s["heading"]) for s in samples if s.get("heading") is not None]
    reversals = 0
    max_heading_change = 0.0
    diffs: list[float] = []
    for prev_heading, curr_heading in zip(headings, headings[1:]):
        diff = _angular_difference(prev_heading, curr_heading)
        diffs.append(diff)
        max_heading_change = max(max_heading_change, diff)
        if diff >= 110.0:
            reversals += 1
    heading_score = 0.0
    if diffs:
        reversal_rate_raw = reversals / len(diffs)
        heading_score = _clamp(
            0.8 * min(1.0, reversals / 2.0)
            + 0.2 * (max_heading_change / 180.0)
            + 0.15 * min(1.0, reversal_rate_raw)
        )

    # 3) Stop-duration spike ------------------------------------------------
    max_stationary_seconds = 0.0
    run_start: datetime | None = None
    prev_sample: Mapping[str, Any] | None = None
    for sample in samples:
        if sample.get("lat") is None or sample.get("lng") is None:
            prev_sample = sample
            continue
        timestamp = _as_aware_utc(sample.get("recorded_at"))
        if prev_sample is not None and prev_sample.get("lat") is not None and prev_sample.get("lng") is not None:
            try:
                moved = haversine_m(
                    Coordinate(lat=float(prev_sample["lat"]), lng=float(prev_sample["lng"])),
                    Coordinate(lat=float(sample["lat"]), lng=float(sample["lng"])),
                )
            except (TypeError, ValueError):
                moved = 0.0
            if moved < 15.0:
                if run_start is None:
                    run_start = _as_aware_utc(prev_sample.get("recorded_at"))
                max_stationary_seconds = max(max_stationary_seconds, (timestamp - run_start).total_seconds())
            else:
                run_start = None
        prev_sample = sample

    stop_reference = float(settings.stopped_alert_seconds or 120)
    effective_stop = max(max_stationary_seconds, float(stopped_seconds or 0.0))
    stop_ratio = effective_stop / max(stop_reference, 1.0)
    stop_score = _clamp((stop_ratio - 0.15) / 0.85)

    # 4) Time-of-day risk weighting ----------------------------------------
    if now is not None:
        local_hour = hour_in_ist(now)
    elif hour is not None:
        local_hour = int(hour) % 24
    elif samples and samples[-1].get("recorded_at") is not None:
        local_hour = hour_in_ist(samples[-1].get("recorded_at"))
    else:
        local_hour = hour_in_ist()
    night_weight = night_risk_weight_for_hour(local_hour)

    # 5) Detour progression rate -------------------------------------------
    deviations = [float(s.get("deviation_m", 0.0) or 0.0) for s in samples]
    current_deviation = max(float(deviation_m or 0.0), deviations[-1] if deviations else 0.0)
    alert_threshold = float(settings.deviation_alert_meters or 120)
    persistence_target = max(1, int(settings.deviation_persistence_points or 3))
    persistence_score = _clamp(int(consecutive_deviations or 0) / persistence_target)
    # Sustained off-corridor movement matters even before the persistence count.
    magnitude_score = _clamp((current_deviation - alert_threshold * 0.5) / 350.0)
    growth_score = 0.0
    if len(deviations) >= 2:
        earlier = min(deviations[:-1])
        growth_score = _clamp((max(current_deviation, deviations[-1]) - earlier) / 300.0)
    detour_ratio_score = 0.0
    if planned_distance_m and planned_distance_m >= 500 and actual_distance_m > 0:
        ratio = actual_distance_m / planned_distance_m
        detour_ratio_score = _clamp((ratio - 1.0) / 0.6)
    detour_score = max(
        persistence_score,
        0.85 * magnitude_score,
        0.80 * growth_score,
        0.90 * detour_ratio_score,
    )
    detour_score = _clamp(detour_score)

    features = {
        "speed_variance": round(speed_variance_score, 4),
        "heading_reversal_rate": round(heading_score, 4),
        "stop_duration_spike": round(stop_score, 4),
        "night_risk_weight": round(night_weight, 4),
        "detour_progression_rate": round(detour_score, 4),
    }
    return {
        "features": features,
        "raw_metrics": {
            "samples": len(samples),
            "speed_mean_mps": round((sum(speeds) / len(speeds)) if speeds else 0.0, 3),
            "speed_std_mps": round(speed_std, 3),
            "speed_cv": round(speed_cv, 3),
            "heading_reversals": reversals,
            "max_heading_change_deg": round(max_heading_change, 1),
            "max_stationary_seconds": round(max_stationary_seconds, 1),
            "stopped_seconds": round(float(stopped_seconds or 0.0), 1),
            "local_hour_ist": local_hour,
            "current_deviation_m": round(current_deviation, 1),
            "consecutive_deviations": int(consecutive_deviations or 0),
            "detour_ratio": round(
                (actual_distance_m / planned_distance_m)
                if planned_distance_m and planned_distance_m > 0
                else 0.0,
                3,
            ),
        },
    }


# ---------------------------------------------------------------------------
# Pure-Python Isolation Forest
# ---------------------------------------------------------------------------


class _IsolationTree:
    __slots__ = ("feature", "threshold", "left", "right", "size", "is_leaf")

    def __init__(self) -> None:
        self.feature: int = -1
        self.threshold: float = 0.0
        self.left: "_IsolationTree | None" = None
        self.right: "_IsolationTree | None" = None
        self.size: int = 0
        self.is_leaf: bool = True


def _average_path_length(n: int) -> float:
    if n <= 1:
        return 0.0
    if n == 2:
        return 1.0
    return 2.0 * (math.log(n - 1.0) + 0.5772156649) - (2.0 * (n - 1.0) / n)


class _IsolationForest:
    """Small deterministic Isolation Forest over [0, 1]-normalized features."""

    def __init__(
        self,
        n_trees: int = 40,
        sample_size: int = 64,
        seed: int = 20261231,
    ) -> None:
        self.n_trees = n_trees
        self.sample_size = sample_size
        self.seed = seed
        self.trees: list[_IsolationTree] = []
        self._train()

    @staticmethod
    def _baseline_samples(rng: random.Random, count: int, dimension: int) -> list[list[float]]:
        """Synthetic baseline of ordinary urban trip kinematics.

        The baseline deliberately covers normal day/night travel, mild speed
        variation, occasional legal turns, and short traffic stops so those do
        not look anomalous on their own. Strong kinematic anomalies fall
        outside this envelope and isolate quickly.
        """
        samples: list[list[float]] = []
        for _ in range(count):
            speed_variance = _clamp(rng.gauss(0.10, 0.12)) * 0.55
            heading_reversal = _clamp(rng.gauss(0.03, 0.06)) * 0.5
            stop_spike = _clamp(rng.gauss(0.08, 0.10)) * 0.5
            night = rng.random()  # day and night are both normal contexts
            detour = _clamp(rng.gauss(0.04, 0.06)) * 0.4
            row = [speed_variance, heading_reversal, stop_spike, night, detour][:dimension]
            while len(row) < dimension:
                row.append(0.0)
            samples.append(row)
        return samples

    def _build_tree(self, data: list[list[float]], depth: int, max_depth: int, rng: random.Random) -> _IsolationTree:
        node = _IsolationTree()
        node.size = len(data)
        if depth >= max_depth or len(data) <= 1:
            return node
        dimension = len(data[0])
        candidate_features = [i for i in range(dimension) if min(r[i] for r in data) < max(r[i] for r in data)]
        if not candidate_features:
            return node
        feature = rng.choice(candidate_features)
        lo = min(r[feature] for r in data)
        hi = max(r[feature] for r in data)
        if hi - lo <= 1e-9:
            return node
        threshold = rng.uniform(lo, hi)
        left_data = [r for r in data if r[feature] < threshold]
        right_data = [r for r in data if r[feature] >= threshold]
        if not left_data or not right_data:
            return node
        node.is_leaf = False
        node.feature = feature
        node.threshold = threshold
        node.left = self._build_tree(left_data, depth + 1, max_depth, rng)
        node.right = self._build_tree(right_data, depth + 1, max_depth, rng)
        return node

    def _train(self) -> None:
        rng = random.Random(self.seed)
        dimension = len(FEATURE_KEYS)
        pool = self._baseline_samples(rng, 320, dimension)
        max_depth = max(4, int(math.ceil(math.log2(max(self.sample_size, 2)))))
        self.trees = []
        for _ in range(self.n_trees):
            subset = rng.sample(pool, min(self.sample_size, len(pool)))
            self.trees.append(self._build_tree(subset, 0, max_depth, rng))

    @staticmethod
    def _path_length(row: Sequence[float], node: _IsolationTree) -> float:
        depth = 0
        current = node
        while not current.is_leaf and current.left is not None and current.right is not None:
            depth += 1
            if row[current.feature] < current.threshold:
                current = current.left
            else:
                current = current.right
        return depth + _average_path_length(current.size)

    def score(self, row: Sequence[float]) -> tuple[float, float]:
        """Return (raw anomaly score in [0,1], normalized anomaly score in [0,1])."""
        path_lengths = [self._path_length(row, tree) for tree in self.trees]
        expected = sum(path_lengths) / max(1, len(path_lengths))
        normalizer = _average_path_length(self.sample_size)
        raw = 2.0 ** (-(expected / max(normalizer, 1e-9)))
        raw = _clamp(raw)
        # Typical inlier scores on the synthetic baseline sit around 0.50-0.54.
        normalized = _clamp((raw - 0.52) / 0.20)
        return raw, normalized


@lru_cache(maxsize=1)
def _get_forest() -> _IsolationForest:
    return _IsolationForest()


def score_kinematic_anomaly(features: Mapping[str, float]) -> dict[str, Any]:
    """Score extracted features with statistical + Isolation Forest fusion."""
    normalized_features = {key: _clamp(float(features.get(key, 0.0) or 0.0)) for key in FEATURE_KEYS}

    statistical_score = sum(
        STAT_WEIGHTS[key] * normalized_features[key] for key in FEATURE_KEYS
    )

    row = [normalized_features[key] for key in FEATURE_KEYS]
    forest_raw, forest_normalized = _get_forest().score(row)

    # Hybrid blend: 50% Isolation Forest multivariate isolation, 50% calibrated
    # statistical kinematic score. Explainability is preserved through the
    # per-feature contributions below.
    combined = _clamp(0.50 * forest_normalized + 0.50 * statistical_score)
    ml_score = int(round(combined * 100))

    contributing_factors: list[dict[str, Any]] = []
    for key in FEATURE_KEYS:
        feature_value = normalized_features[key]
        weight = STAT_WEIGHTS[key]
        # Contribution in ML-score points (scaled to the 0..100 ml score).
        contribution = 100.0 * 0.50 * weight * feature_value
        if feature_value >= 0.12 and contribution >= 0.8:
            contributing_factors.append(
                {
                    "factor": key,
                    "label": FEATURE_LABELS[key],
                    "source": "ml",
                    "value": round(feature_value, 3),
                    "contribution": round(contribution, 1),
                }
            )
    if forest_normalized >= 0.25:
        contributing_factors.append(
            {
                "factor": "isolation_forest",
                "label": FEATURE_LABELS["isolation_forest"],
                "source": "ml",
                "value": round(forest_raw, 3),
                "contribution": round(100.0 * 0.50 * forest_normalized, 1),
            }
        )
    contributing_factors.sort(key=lambda item: item["contribution"], reverse=True)

    return {
        "ml_anomaly_score": ml_score,
        "statistical_score": round(statistical_score * 100.0, 1),
        "isolation_forest_raw_score": round(forest_raw, 4),
        "isolation_forest_score": int(round(forest_normalized * 100.0)),
        "is_anomaly": ml_score >= 40,
        "contributing_factors": contributing_factors[:6],
    }


def analyze_kinematic_anomaly(
    history: Sequence[Mapping[str, Any]] | Iterable[Mapping[str, Any]] | None,
    *,
    deviation_m: float = 0.0,
    consecutive_deviations: int = 0,
    stopped_seconds: float = 0.0,
    actual_distance_m: float = 0.0,
    planned_distance_m: float = 0.0,
    now: datetime | None = None,
    hour: int | None = None,
) -> dict[str, Any]:
    """Full pipeline: extract kinematic features and score anomaly risk."""
    extracted = extract_kinematic_features(
        history,
        deviation_m=deviation_m,
        consecutive_deviations=consecutive_deviations,
        stopped_seconds=stopped_seconds,
        actual_distance_m=actual_distance_m,
        planned_distance_m=planned_distance_m,
        now=now,
        hour=hour,
    )
    scored = score_kinematic_anomaly(extracted["features"])
    return {
        **scored,
        "kinematic_features": extracted["features"],
        "raw_metrics": extracted["raw_metrics"],
        "model": "hybrid_statistical_isolation_forest_v1",
    }
