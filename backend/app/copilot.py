from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from .rag import (
    format_citations,
    knowledge_base_info,
    retrieve_advisories,
)

IST = timezone(timedelta(hours=5, minutes=30))


def _current_ist_hour() -> int:
    return datetime.now(timezone.utc).astimezone(IST).hour


def _infer_anomaly_type(
    reasons: Sequence[str],
    question: str,
    deviation_m: float,
    anomaly_type: str | None,
) -> str | None:
    if anomaly_type:
        return anomaly_type
    text = " ".join([str(r) for r in reasons]) + " " + (question or "")
    lowered = text.lower()
    if "detour" in lowered or "exceeds planned" in lowered or "long-route" in lowered:
        return "detour"
    if "unscheduled stop" in lowered or "stop lasting" in lowered or "stopped" in lowered:
        return "long_stop"
    if (
        "deviation" in lowered
        or "corridor" in lowered
        or "off-route" in lowered
        or "off route" in lowered
        or deviation_m > 120
    ):
        return "off_route"
    if "speed" in lowered:
        return "speed_anomaly"
    if "scam" in lowered or "fare" in lowered or "meter" in lowered:
        return "fare_overcharge"
    return None


def generate_copilot_guidance(
    risk_score: int,
    risk_level: str,
    deviation_m: float,
    reasons: Sequence[str],
    question: str = "",
    solo_mode: bool = False,
    city: str | None = None,
    hour: int | None = None,
    anomaly_type: str | None = None,
    ml_anomaly_score: int | None = None,
    contributing_factors: Sequence[Any] | None = None,
) -> dict:
    """
    Translate deterministic risk metrics plus grounded local advisories into
    calm, practical passenger guidance.

    This layer NEVER overrides deterministic risk scores or triggers emergency
    dispatch. It answers with cited local transit advisories retrieved from the
    zero-external-API RAG index in ``rag.py``.
    """
    q = (question or "").strip().lower()
    local_hour = int(hour) % 24 if hour is not None else _current_ist_hour()
    effective_anomaly = _infer_anomaly_type(reasons, question or "", deviation_m, anomaly_type)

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

    # --- Local grounded advisory retrieval (RAG) --------------------------
    query_parts = [question or "", " ".join(str(r) for r in reasons)]
    if effective_anomaly:
        query_parts.append(effective_anomaly.replace("_", " "))
    if city:
        query_parts.append(city)
    query = " ".join(part for part in query_parts if part).strip()

    results: list[dict[str, Any]] = []
    if query:
        results = retrieve_advisories(
            query,
            city=city,
            hour=local_hour,
            anomaly_type=effective_anomaly,
            top_k=3,
        )
    if not results and (risk_level in ("high", "medium") or risk_score >= 35):
        results = retrieve_advisories(
            "route deviation safety helpline emergency 112 181",
            city=city,
            hour=local_hour,
            anomaly_type=effective_anomaly,
            top_k=2,
        )
    if not results and city:
        results = retrieve_advisories(
            "city transit fare safety auto cab",
            city=city,
            hour=local_hour,
            anomaly_type=effective_anomaly,
            top_k=2,
        )

    citations = format_citations(results, max_items=3)
    grounded_sentence = ""
    if results:
        top = results[0]
        grounded_sentence = f"Grounded local advisory ({top['title']}): {top['summary']}"

        # Surface up to two grounded passenger steps from the best local source.
        existing_steps = {step.strip().lower() for step in steps}
        for step in (top.get("passenger_steps") or [])[:2]:
            candidate = f"Local advisory — {top['title']}: {step}"
            if candidate.strip().lower() not in existing_steps:
                steps.append(candidate)
                existing_steps.add(candidate.strip().lower())

    if q:
        if "scam" in q or "why" in q or "alert" in q:
            reason_text = "; ".join(reasons) if reasons else "no significant route anomaly"
            answer = (
                f"Wayora AI flagged a {risk_level} risk level (score {risk_score}/100) based strictly on "
                f"deterministic checks: {reason_text}. A deviation alone is not proof of a scam, so verify road conditions first."
            )
        elif any(
            keyword in q
            for keyword in (
                "fare", "rate", "meter", "auto", "cab", "taxi", "night", "surcharge",
                "airport", "toll", "charge", "tariff", "rupee", "cost", "price",
            )
        ):
            if grounded_sentence:
                answer = f"Here is the grounded local fare/transit guidance. {grounded_sentence}"
            else:
                answer = f"{headline} {steps[0]}"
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

    if grounded_sentence and grounded_sentence not in answer:
        answer = f"{answer} {grounded_sentence}".strip()

    response: dict[str, Any] = {
        "headline": headline,
        "summary": answer,
        "suggested_steps": steps,
        "deterministic_risk_score": risk_score,
        "deterministic_risk_level": risk_level,
        "decision_authority": "deterministic_rules_only",
        "citations": citations,
        "grounded_advisories": [
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "category": item.get("category"),
                "score": item.get("score"),
                "rules": item.get("rules", []),
                "sources": item.get("sources", []),
            }
            for item in results
        ],
        "rag": {
            "engine": "local_hybrid_tfidf_semantic_metadata_v1",
            "requires_external_api": False,
            "documents_indexed": knowledge_base_info()["document_count"],
            "city": city,
            "local_hour_ist": local_hour,
            "anomaly_type": effective_anomaly,
        },
    }
    if ml_anomaly_score is not None:
        response["ml_anomaly_score"] = ml_anomaly_score
        response["contributing_factors"] = list(contributing_factors or [])
    return response
