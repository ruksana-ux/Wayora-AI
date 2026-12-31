from .config import settings
from .geo import detour_ratio
from .schemas import Coordinate


def assess_point(
    point: Coordinate,
    route: list[Coordinate],
    speed_mps: float | None,
    stopped_seconds: float,
    deviation_m: float,
    solo_mode: bool,
    consecutive_deviations: int = 0,
    actual_distance_m: float = 0.0,
    planned_distance_m: float = 0.0,
) -> dict:
    """Explainable deterministic risk assessment. Detects route mismatch, not criminal intent."""
    reasons: list[str] = []
    score = 0

    if deviation_m > settings.deviation_alert_meters:
        score += 35
        reasons.append(f"GPS point is {round(deviation_m)}m outside the planned route corridor")
    if deviation_m > 300:
        score += 20
        reasons.append("Large route-corridor deviation (>300m)")
    if consecutive_deviations >= settings.deviation_persistence_points:
        score += 15
        reasons.append(f"Persistent deviation across {consecutive_deviations} consecutive updates")
    if stopped_seconds >= settings.stopped_alert_seconds:
        score += 20
        reasons.append(f"Unscheduled stop lasting {int(stopped_seconds)}s")
    if solo_mode and deviation_m > settings.deviation_alert_meters:
        score += 10
        reasons.append("Solo mode: route deviation requires a check-in")
    if planned_distance_m >= 500 and detour_ratio(actual_distance_m, planned_distance_m) > 1.4:
        score += 20
        reasons.append("Travelled distance significantly exceeds planned route (possible long-route detour)")
    if speed_mps is not None and speed_mps > 45:
        score += 10
        reasons.append("Unusually high reported speed; verify GPS accuracy")

    score = min(score, 100)
    level = "high" if score >= 65 else "medium" if score >= 35 else "low"
    persistent = consecutive_deviations >= settings.deviation_persistence_points

    if score >= 65:
        msg = "Significant route or stop anomaly detected. Please verify your route and check in."
    elif score >= 35:
        msg = "Route difference detected. Please verify road conditions; this is not proof of wrongdoing."
    else:
        msg = "No significant route anomaly detected."

    return {
        "risk_score": score,
        "risk_level": level,
        "reasons": reasons,
        "deviation_m": round(deviation_m, 1),
        "stopped_seconds": round(stopped_seconds, 1),
        "consecutive_deviations": consecutive_deviations,
        "persistent_deviation": persistent,
        "message": msg,
    }
