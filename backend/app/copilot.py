from typing import Sequence


def generate_copilot_guidance(
    risk_score: int,
    risk_level: str,
    deviation_m: float,
    reasons: Sequence[str],
    question: str = "",
    solo_mode: bool = False,
) -> dict:
    """
    Translates deterministic risk metrics into calm, practical passenger guidance.
    This layer NEVER overrides deterministic risk scores or triggers emergency dispatch.
    """
    q = question.strip().lower()

    if risk_level == "high" or risk_score >= 65:
        headline = "Stay calm and verify your route now."
        steps = [
            f"Your GPS is currently {round(deviation_m)}m from the planned corridor.",
            "Ask the driver calmly why the route changed—traffic or roadblocks can cause detours.",
            "If the explanation feels unclear, share your live trip with a trusted contact or ask to stop in a well-lit public area.",
            "If you feel unsafe, use the confirmed SOS button or call local emergency services directly.",
        ]
    elif risk_level == "medium" or risk_score >= 35:
        headline = "Minor route difference detected — worth a quick check."
        steps = [
            f"Your location is {round(deviation_m)}m from the baseline route, which can happen during normal traffic diversions.",
            "Check your map and confirm whether the driver is heading toward your destination.",
        ]
    else:
        headline = "Your route looks normal."
        steps = [
            "You are within the expected route corridor.",
            "Keep location sharing active if you want continuous monitoring" + (" (Solo Mode active)." if solo_mode else "."),
        ]

    if q:
        if "scam" in q or "why" in q or "alert" in q:
            reason_text = "; ".join(reasons) if reasons else "no significant route anomaly"
            answer = (
                f"Wayora AI flagged a {risk_level} risk level (score {risk_score}/100) based strictly on "
                f"deterministic checks: {reason_text}. A deviation alone is not proof of a scam, so verify road conditions first."
            )
        elif "police" in q or "help" in q or "sos" in q:
            answer = (
                "If you need immediate help, contact your local emergency number directly. "
                "You can also use the Nearby Police Stations directory or trigger confirmed SOS to alert your trusted contacts."
            )
        elif "share" in q or "contact" in q:
            answer = (
                "You can add trusted contacts and share your live trip link with them after they accept your invitation."
            )
        else:
            answer = f"{headline} {steps[0]}"
    else:
        answer = f"{headline} {' '.join(steps[:2])}"

    return {
        "headline": headline,
        "summary": answer,
        "suggested_steps": steps,
        "deterministic_risk_score": risk_score,
        "deterministic_risk_level": risk_level,
        "decision_authority": "deterministic_rules_only",
    }
