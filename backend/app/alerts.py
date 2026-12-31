import logging
from .config import settings
from .copilot import generate_copilot_guidance
from .push import dispatch_high_priority_push, is_high_priority_risk

logger = logging.getLogger("wayora.alerts")


def enrich_alert_payload(
    payload: dict,
    solo_mode: bool = False,
    *,
    city: str | None = None,
    hour: int | None = None,
) -> dict:
    """Attach calm, locally grounded co-pilot guidance to an alert payload."""
    guidance = generate_copilot_guidance(
        risk_score=int(payload.get("risk_score", 0)),
        risk_level=str(payload.get("risk_level", "low")),
        deviation_m=float(payload.get("deviation_m", 0.0)),
        reasons=payload.get("reasons", []),
        solo_mode=solo_mode,
        city=city or payload.get("city"),
        hour=hour,
        ml_anomaly_score=payload.get("ml_anomaly_score"),
        contributing_factors=payload.get("contributing_factors"),
    )
    return {**payload, "copilot_guidance": guidance}


async def notify_contact(phone_e164: str, message: str) -> dict:
    # Safe default: do not silently send messages. Configure Twilio only after consent/legal review.
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number):
        logger.warning("NOT SENT (demo mode) to %s: %s", phone_e164, message)
        return {
            "sent": False,
            "verified_delivery": False,
            "provider": "console",
            "detail": "Notification provider is not configured",
        }
    try:
        from twilio.rest import Client
        client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
        result = client.messages.create(body=message, from_=settings.twilio_from_number, to=phone_e164)
        return {
            "sent": True,
            "verified_delivery": bool(getattr(result, "sid", None)),
            "provider": "twilio",
            "message_id": result.sid,
        }
    except Exception:
        logger.exception("Contact notification failed")
        return {
            "sent": False,
            "verified_delivery": False,
            "provider": "twilio",
            "detail": "Provider send failed",
        }


async def dispatch_high_priority_alert_push(
    device_tokens: list,
    alert_payload: dict,
    solo_mode: bool = False,
) -> dict:
    """Send high-priority FCM push alongside the WebSocket alert pipeline.

    Only Level-2 (medium) and Level-3 (high) risk alerts wake locked screens.
    """
    enriched = (
        alert_payload
        if "copilot_guidance" in alert_payload
        else enrich_alert_payload(alert_payload, solo_mode=solo_mode)
    )
    if not is_high_priority_risk(enriched.get("risk_level"), enriched.get("risk_score")):
        return await dispatch_high_priority_push([], enriched)

    tokens = list(device_tokens or [])
    logger.info(
        "event=push_dispatch trip_id=%s risk_level=%s device_count=%s",
        enriched.get("trip_id"),
        enriched.get("risk_level"),
        len(tokens),
    )
    return await dispatch_high_priority_push(tokens, enriched)


async def dispatch_sos_notifications(contacts: list, message: str) -> dict:
    outcomes = []
    verified_count = 0
    for c in contacts:
        if getattr(c, "consent_status", "pending") != "accepted":
            outcomes.append(
                {
                    "sent": False,
                    "verified_delivery": False,
                    "provider": "consent_gate",
                    "contact": c.name,
                    "detail": f"Skipped: contact consent is {getattr(c, 'consent_status', 'pending')}",
                }
            )
            continue
        res = await notify_contact(c.phone_e164, message)
        res["contact"] = c.name
        if res.get("verified_delivery"):
            verified_count += 1
        outcomes.append(res)
    return {
        "outcomes": outcomes,
        "verified_deliveries": verified_count,
        "total_contacts": len(contacts),
    }
