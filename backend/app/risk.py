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
    ml_anomaly: dict | None = None,
) -> dict:
    """Explainable hybrid risk assessment.

    Deterministic Haversine/corridor rules are the non-negotiable safety floor.
    An optional ML kinematic anomaly result can raise (never lower) the final
    score: ``risk_score = max(deterministic, round(0.7*det + 0.3*ml))``.
    This detects route mismatch and anomalous kinematics, not criminal intent.
    """
    reasons: list[str] = []
    deterministic_factors: list[dict] = []
    score = 0

    def add_deterministic(points: int, factor: str, reason: str) -> None:
        nonlocal score
        score += points
        reasons.append(reason)
        deterministic_factors.append(
            {
                "factor": factor,
                "label": reason,
                "source": "deterministic",
                "value": points,
                "contribution": float(points),
            }
        )

    if deviation_m > settings.deviation_alert_meters:
        add_deterministic(
            35,
            "route_corridor_deviation",
            f"GPS point is {round(deviation_m)}m outside the planned route corridor",
        )
    if deviation_m > 300:
        add_deterministic(20, "large_corridor_deviation", "Large route-corridor deviation (>300m)")
    if consecutive_deviations >= settings.deviation_persistence_points:
        add_deterministic(
            15,
            "persistent_deviation",
            f"Persistent deviation across {consecutive_deviations} consecutive updates",
        )
    if stopped_seconds >= settings.stopped_alert_seconds:
        add_deterministic(
            20,
            "unscheduled_stop",
            f"Unscheduled stop lasting {int(stopped_seconds)}s",
        )
    if solo_mode and deviation_m > settings.deviation_alert_meters:
        add_deterministic(10, "solo_mode_deviation", "Solo mode: route deviation requires a check-in")
    if planned_distance_m >= 500 and detour_ratio(actual_distance_m, planned_distance_m) > 1.4:
        add_deterministic(
            20,
            "detour_distance_ratio",
            "Travelled distance significantly exceeds planned route (possible long-route detour)",
        )
    if speed_mps is not None and speed_mps > 45:
        add_deterministic(10, "excessive_speed", "Unusually high reported speed; verify GPS accuracy")

    deterministic_score = min(score, 100)

    ml_anomaly_score = 0
    ml_factors: list[dict] = []
    ml_payload = ml_anomaly if isinstance(ml_anomaly, dict) else None
    if ml_payload is not None:
        try:
            ml_anomaly_score = max(0, min(100, int(round(float(ml_payload.get("ml_anomaly_score", 0))))))
        except (TypeError, ValueError):
            ml_anomaly_score = 0
        for factor in ml_payload.get("contributing_factors", []) or []:
            if isinstance(factor, dict):
                ml_factors.append({**factor, "source": factor.get("source", "ml")})

    if ml_payload is None or ml_anomaly_score <= 0:
        final_score = deterministic_score
    else:
        # Deterministic safety floor: ML can only raise the score, never lower it.
        hybrid_score = round(0.7 * deterministic_score + 0.3 * ml_anomaly_score)
        final_score = min(100, max(deterministic_score, hybrid_score))

    contributing_factors = deterministic_factors + ml_factors
    contributing_factors.sort(key=lambda item: float(item.get("contribution", 0.0)), reverse=True)

    level = "high" if final_score >= 65 else "medium" if final_score >= 35 else "low"
    persistent = consecutive_deviations >= settings.deviation_persistence_points

    if final_score >= 65:
        msg = "Significant route or stop anomaly detected. Please verify your route and check in."
    elif final_score >= 35:
        msg = "Route difference detected. Please verify road conditions; this is not proof of wrongdoing."
    else:
        msg = "No significant route anomaly detected."

    return {
        "risk_score": final_score,
        "risk_level": level,
        "reasons": reasons,
        "deviation_m": round(deviation_m, 1),
        "stopped_seconds": round(stopped_seconds, 1),
        "consecutive_deviations": consecutive_deviations,
        "persistent_deviation": persistent,
        "message": msg,
        "deterministic_score": deterministic_score,
        "ml_anomaly_score": ml_anomaly_score,
        "contributing_factors": contributing_factors,
    }
