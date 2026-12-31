"""High-priority Firebase Cloud Messaging (FCM HTTP v1) push adapter.

Without ``FIREBASE_CREDENTIALS_JSON`` the adapter operates in an explicit
verified dry-run/log mode: payloads are built and logged, nothing is sent, and
``verified_delivery`` is always ``False``.
"""

import json
import logging
import time
from typing import Any, Optional

import httpx

from .config import settings

logger = logging.getLogger("wayora.push")

SOS_CHANNEL_ID = "wayora_sos_alerts"
SOS_CHANNEL_NAME = "Wayora SOS Alerts"
FCM_PRIORITY_HIGH = "high"
FCM_ANDROID_NOTIFICATION_PRIORITY = "PRIORITY_MAX"
SOS_VIBRATION_PATTERN = [0, 500, 250, 500, 250, 1000]
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
FCM_ENDPOINT_TEMPLATE = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"

RISK_LEVELS = {"low": 1, "medium": 2, "high": 3}

_access_token_cache: dict[str, tuple[str, float]] = {}


class PushConfigurationError(ValueError):
    """Raised when FCM credentials are present but unusable."""


def normalize_risk_level(risk_level: Any = None, risk_score: Any = None) -> str:
    """Return low/medium/high from an explicit level, falling back to score thresholds."""
    if isinstance(risk_level, str):
        normalized = risk_level.strip().lower()
        if normalized in RISK_LEVELS:
            return normalized
    try:
        score = int(risk_score)
    except (TypeError, ValueError):
        score = 0
    if score >= 65:
        return "high"
    if score >= 35:
        return "medium"
    return "low"


def emergency_level(risk_level: Any = None, risk_score: Any = None) -> int:
    """Map risk to the product's 3-level emergency scale (Level-1/2/3)."""
    return RISK_LEVELS[normalize_risk_level(risk_level, risk_score)]


def is_high_priority_risk(risk_level: Any = None, risk_score: Any = None) -> bool:
    """Level-2 (medium) and Level-3 (high) alerts wake the device with high priority."""
    return emergency_level(risk_level, risk_score) >= 2


def mask_token(token: str) -> str:
    if not token:
        return "****"
    if len(token) <= 8:
        return f"{token[:2]}…{token[-2:]}"
    return f"{token[:4]}…{token[-4:]}"


def _alert_kind(alert: dict) -> str:
    alert_type = str(alert.get("type") or "safety_alert").lower()
    if alert_type in {"user_sos", "sos", "sos_recorded"}:
        return "SOS Alert"
    if alert_type in {"safety_alert", "route_or_stop_alert"}:
        return "Safety Alert"
    return "Safety Alert"


def build_alert_push_content(alert: dict) -> dict:
    """Build title/body/data for a Level-2 or Level-3 alert."""
    risk_level = normalize_risk_level(alert.get("risk_level"), alert.get("risk_score"))
    level = emergency_level(risk_level)
    trip_id = str(alert.get("trip_id") or "")
    alert_type = str(alert.get("type") or "safety_alert")
    kind = _alert_kind(alert)

    title = f"Wayora AI Level-{level} {kind}"
    default_body = (
        f"Level-{level} {risk_level.upper()} risk detected on trip {trip_id[:8] or 'unknown'}. "
        "Open Wayora AI and check in."
    )
    message = alert.get("message")
    body = str(message).strip() if isinstance(message, str) and message.strip() else default_body

    reasons = alert.get("reasons")
    if not isinstance(reasons, list):
        reasons = []

    score = alert.get("risk_score", 0)
    try:
        score_value = int(score)
    except (TypeError, ValueError):
        score_value = 0

    data = {
        "type": alert_type,
        "alert_kind": kind,
        "trip_id": trip_id,
        "risk_level": risk_level,
        "risk_score": str(score_value),
        "emergency_level": str(level),
        "channel_id": SOS_CHANNEL_ID,
        "priority": FCM_PRIORITY_HIGH,
        "sound": "default",
        "vibrate": "true",
        "vibration_pattern": ",".join(str(v) for v in SOS_VIBRATION_PATTERN),
        "deviation_m": str(alert.get("deviation_m", "")),
        "reasons": json.dumps(reasons[:4]),
    }
    for key in ("lat", "lng", "tier", "sos_tier"):
        if alert.get(key) is not None:
            data[key] = str(alert.get(key))

    return {
        "title": title,
        "body": body[:240],
        "data": data,
        "risk_level": risk_level,
        "emergency_level": level,
    }


def build_fcm_message(device_token: str, alert: dict) -> dict:
    """Build an FCM HTTP v1 message with Android high-priority wake-up settings."""
    content = build_alert_push_content(alert)
    return {
        "message": {
            "token": device_token,
            "notification": {
                "title": content["title"],
                "body": content["body"],
            },
            "data": content["data"],
            "android": {
                # Lowcase "high" is used intentionally by the product requirement.
                "priority": FCM_PRIORITY_HIGH,
                "ttl": "3600s",
                "notification": {
                    "channel_id": SOS_CHANNEL_ID,
                    "sound": "default",
                    "default_sound": True,
                    "default_vibrate_timings": True,
                    "vibrate_timing": SOS_VIBRATION_PATTERN,
                    "visibility": "PUBLIC",
                    "notification_priority": FCM_ANDROID_NOTIFICATION_PRIORITY,
                    "tag": f"wayora-{content['risk_level']}-{content['data']['trip_id'][:16]}",
                },
            },
            "apns": {
                "headers": {
                    "apns-priority": "10",
                    "apns-push-type": "alert",
                },
                "payload": {
                    "aps": {
                        "sound": "default",
                        "interruption-level": "time-sensitive",
                    }
                },
            },
        }
    }


def parse_fcm_credentials(raw: Optional[str] = None) -> Optional[dict]:
    """Parse FIREBASE_CREDENTIALS_JSON. Returns None when unset (dry-run mode)."""
    value = (settings.firebase_credentials_json if raw is None else raw) or ""
    value = value.strip()
    if not value:
        return None
    try:
        info = json.loads(value)
    except json.JSONDecodeError as exc:
        raise PushConfigurationError(f"FIREBASE_CREDENTIALS_JSON is not valid JSON: {exc}") from exc
    if not isinstance(info, dict):
        raise PushConfigurationError("FIREBASE_CREDENTIALS_JSON must contain a service-account JSON object")
    missing = [key for key in ("client_email", "private_key", "project_id") if not info.get(key)]
    if missing:
        raise PushConfigurationError(
            "FIREBASE_CREDENTIALS_JSON is missing required service-account field(s): " + ", ".join(missing)
        )
    return info


def is_fcm_configured() -> bool:
    try:
        return parse_fcm_credentials() is not None
    except PushConfigurationError:
        return False


def fcm_request_headers(access_token: str) -> dict:
    return {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }


async def get_fcm_access_token(credentials: dict) -> str:
    """Obtain and cache an OAuth2 access token from a service-account JSON dict."""
    client_email = str(credentials["client_email"])
    token_uri = str(credentials.get("token_uri") or DEFAULT_TOKEN_URI)
    cache_key = f"{client_email}|{token_uri}"
    now = time.time()
    cached = _access_token_cache.get(cache_key)
    if cached and cached[1] - 60 > now:
        return cached[0]

    try:
        import google.auth.crypt
        import google.auth.jwt
    except ImportError as exc:  # pragma: no cover - dependency is in requirements.txt
        raise PushConfigurationError("google-auth is required for live FCM delivery") from exc

    try:
        signer = google.auth.crypt.RSASigner.from_service_account_info(credentials)
        payload = {
            "iss": client_email,
            "scope": FCM_SCOPE,
            "aud": token_uri,
            "iat": int(now),
            "exp": int(now) + 3600,
        }
        assertion = google.auth.jwt.encode(signer, payload).decode("utf-8")
    except Exception as exc:
        raise PushConfigurationError(f"Unable to sign FCM service-account assertion: {exc}") from exc

    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            token_uri,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
    if response.status_code >= 400:
        raise PushConfigurationError(
            f"FCM OAuth token request failed ({response.status_code}): {response.text[:200]}"
        )
    try:
        body = response.json()
        access_token = str(body["access_token"])
        expires_in = int(body.get("expires_in", 3600))
    except Exception as exc:
        raise PushConfigurationError("FCM OAuth token response was missing access_token") from exc
    _access_token_cache[cache_key] = (access_token, now + expires_in)
    return access_token


async def post_fcm_message(
    *,
    project_id: str,
    access_token: str,
    message: dict,
    client: Optional[httpx.AsyncClient] = None,
) -> dict:
    """POST one FCM HTTP v1 message. Never raises for provider HTTP errors."""
    url = FCM_ENDPOINT_TEMPLATE.format(project_id=project_id)
    headers = fcm_request_headers(access_token)
    try:
        if client is not None:
            response = await client.post(url, headers=headers, json=message)
        else:
            async with httpx.AsyncClient(timeout=10) as local_client:
                response = await local_client.post(url, headers=headers, json=message)
    except Exception as exc:
        return {
            "ok": False,
            "status_code": None,
            "message_name": None,
            "error": f"FCM request failed: {exc}",
        }

    try:
        body = response.json()
    except Exception:
        body = None

    ok = 200 <= response.status_code < 300
    message_name = body.get("name") if isinstance(body, dict) else None
    error = None
    if not ok:
        if isinstance(body, dict):
            error_obj = body.get("error")
            if isinstance(error_obj, dict):
                error = str(error_obj.get("message") or error_obj)
            else:
                error = str(error_obj or body)[:300]
        else:
            error = (response.text or f"HTTP {response.status_code}")[:300]
    return {
        "ok": ok,
        "status_code": response.status_code,
        "message_name": message_name,
        "error": error,
    }


def _extract_token(item: Any) -> Optional[str]:
    if isinstance(item, str):
        token = item
    elif isinstance(item, dict):
        token = item.get("device_token")
    else:
        token = getattr(item, "device_token", None)
    if isinstance(token, str) and token.strip():
        return token.strip()
    return None


def summarize_push_result(result: dict) -> dict:
    """Return a safe summary (never includes device tokens or raw payloads)."""
    return {
        "provider": result.get("provider", "fcm"),
        "mode": result.get("mode", "unknown"),
        "configured": bool(result.get("configured", False)),
        "sent": int(result.get("sent", 0)),
        "attempted": int(result.get("attempted", 0)),
        "verified_delivery": bool(result.get("verified_delivery", False)),
        "verified_deliveries": int(result.get("verified_deliveries", 0)),
        "total_tokens": int(result.get("total_tokens", 0)),
        "detail": result.get("detail", ""),
    }


async def dispatch_high_priority_push(
    device_tokens: list,
    alert: dict,
    *,
    credentials_json: Optional[str] = None,
) -> dict:
    """Send Level-2/3 alert pushes to all tokens, or clearly report dry-run/skip."""
    tokens: list[str] = []
    for item in device_tokens:
        token = _extract_token(item)
        if token and token not in tokens:
            tokens.append(token)

    risk_level = normalize_risk_level(alert.get("risk_level"), alert.get("risk_score"))
    level = emergency_level(risk_level)
    total = len(tokens)

    if level < 2:
        return {
            "provider": "fcm",
            "mode": "skipped",
            "configured": is_fcm_configured(),
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": total,
            "detail": f"High-priority push skipped: risk level {risk_level} is below Level-2.",
            "outcomes": [],
        }

    if total == 0:
        return {
            "provider": "fcm",
            "mode": "skipped",
            "configured": is_fcm_configured(),
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": 0,
            "detail": "No registered mobile devices for this passenger.",
            "outcomes": [],
        }

    messages = [(token, build_fcm_message(token, alert)) for token in tokens]

    raw_credentials = settings.firebase_credentials_json if credentials_json is None else credentials_json
    raw_credentials = (raw_credentials or "").strip()

    # Verified dry-run/log mode when credentials are not configured.
    if not raw_credentials:
        outcomes = []
        for token, message in messages:
            content = build_alert_push_content(alert)
            logger.warning(
                "FCM DRY-RUN (not sent) token=%s level=%s trip=%s title=%s",
                mask_token(token),
                content["emergency_level"],
                content["data"]["trip_id"],
                content["title"],
            )
            outcomes.append(
                {
                    "token_preview": mask_token(token),
                    "sent": False,
                    "verified_delivery": False,
                    "provider": "fcm_dry_run",
                    "detail": "FIREBASE_CREDENTIALS_JSON is not configured; payload logged only, no live delivery claimed.",
                    "payload": message["message"],
                }
            )
        return {
            "provider": "fcm",
            "mode": "dry_run",
            "configured": False,
            "sent": 0,
            "attempted": 0,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": total,
            "detail": "FIREBASE_CREDENTIALS_JSON is not configured; high-priority FCM push ran in verified dry-run/log mode.",
            "outcomes": outcomes,
        }

    try:
        credentials = parse_fcm_credentials(raw_credentials)
    except PushConfigurationError as exc:
        logger.error("FCM push configuration error: %s", exc)
        return {
            "provider": "fcm",
            "mode": "misconfigured",
            "configured": True,
            "sent": 0,
            "attempted": total,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": total,
            "detail": str(exc),
            "outcomes": [
                {
                    "token_preview": mask_token(token),
                    "sent": False,
                    "verified_delivery": False,
                    "provider": "fcm",
                    "detail": str(exc),
                }
                for token in tokens
            ],
        }

    assert credentials is not None
    project_id = str(credentials["project_id"])

    try:
        access_token = await get_fcm_access_token(credentials)
    except Exception as exc:
        detail = f"FCM OAuth token unavailable: {exc}"
        logger.error(detail)
        return {
            "provider": "fcm",
            "mode": "live",
            "configured": True,
            "sent": 0,
            "attempted": total,
            "verified_delivery": False,
            "verified_deliveries": 0,
            "total_tokens": total,
            "detail": detail,
            "outcomes": [
                {
                    "token_preview": mask_token(token),
                    "sent": False,
                    "verified_delivery": False,
                    "provider": "fcm",
                    "detail": detail,
                }
                for token in tokens
            ],
        }

    outcomes = []
    sent_count = 0
    verified_count = 0
    for token, message in messages:
        response = await post_fcm_message(
            project_id=project_id,
            access_token=access_token,
            message=message,
        )
        ok = bool(response.get("ok"))
        message_name = response.get("message_name")
        verified = bool(ok and message_name)
        if ok:
            sent_count += 1
        if verified:
            verified_count += 1
        detail = (
            f"FCM accepted message {message_name}"
            if ok
            else str(response.get("error") or f"FCM HTTP {response.get('status_code')}")
        )
        logger.info(
            "FCM push token=%s sent=%s verified=%s detail=%s",
            mask_token(token),
            ok,
            verified,
            detail,
        )
        outcomes.append(
            {
                "token_preview": mask_token(token),
                "sent": ok,
                "verified_delivery": verified,
                "provider": "fcm",
                "status_code": response.get("status_code"),
                "message_name": message_name,
                "detail": detail,
            }
        )

    all_verified = total > 0 and verified_count == total
    return {
        "provider": "fcm",
        "mode": "live",
        "configured": True,
        "sent": sent_count,
        "attempted": total,
        "verified_delivery": all_verified,
        "verified_deliveries": verified_count,
        "total_tokens": total,
        "detail": (
            f"FCM accepted {sent_count}/{total} high-priority message(s); "
            f"{verified_count} verified response(s)."
        ),
        "outcomes": outcomes,
    }
