from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Wayora AI"
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./wayora.db"
    frontend_origins: str = "http://localhost:5173"
    osrm_base_url: str = "https://router.project-osrm.org"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    deviation_alert_meters: float = 120.0
    deviation_persistence_points: int = 3
    stopped_alert_seconds: int = 120
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    # Firebase Cloud Messaging (FCM HTTP v1) service-account JSON. Empty = verified dry-run.
    firebase_credentials_json: str = ""
    jwt_secret: str = "dev-only-change-me-before-production-32bytes"
    jwt_expire_minutes: int = 1440
    require_auth: bool = False
    # Symmetric encryption key for ambient audio evidence at rest. Empty = ephemeral dev key.
    wayora_evidence_key: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
