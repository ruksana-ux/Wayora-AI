from abc import ABC, abstractmethod
from typing import Literal, Optional
from pydantic import BaseModel, Field
from .schemas import Coordinate


class NormalizedRideImport(BaseModel):
    platform: Literal["uber", "ola", "namma_yatri", "international"]
    external_ride_id: str = Field(min_length=1, max_length=120)
    origin: Coordinate
    destination: Coordinate
    destination_label: str = "Destination"
    vehicle_label: Optional[str] = None
    verified_partner_api: bool = False


class RidePlatformAdapter(ABC):
    platform_name: str
    region_scope: str

    def is_configured(self) -> bool:
        # Official partner OAuth/API credentials are required before live polling.
        return False

    @abstractmethod
    def parse_official_payload(self, payload: dict) -> NormalizedRideImport:
        """Normalize an official partner API / user-consented ride export payload."""

    async def fetch_active_ride(self, external_ride_id: str, access_token: str) -> NormalizedRideImport:
        raise NotImplementedError(
            f"{self.platform_name} partner API client is not configured. "
            "Supply official partner credentials and OAuth consent before enabling live ride fetch."
        )


class UberAdapter(RidePlatformAdapter):
    platform_name = "uber"
    region_scope = "Global"

    def parse_official_payload(self, payload: dict) -> NormalizedRideImport:
        pickup = payload["pickup"]
        dropoff = payload["dropoff"]
        return NormalizedRideImport(
            platform="uber",
            external_ride_id=str(payload["request_id"]),
            origin=Coordinate(lat=pickup["latitude"], lng=pickup["longitude"]),
            destination=Coordinate(lat=dropoff["latitude"], lng=dropoff["longitude"]),
            destination_label=dropoff.get("alias") or payload.get("destination_label", "Uber Destination"),
            vehicle_label=payload.get("vehicle_plate"),
            verified_partner_api=self.is_configured(),
        )


class OlaAdapter(RidePlatformAdapter):
    platform_name = "ola"
    region_scope = "India / APAC"

    def parse_official_payload(self, payload: dict) -> NormalizedRideImport:
        src = payload["pickup_latlng"]
        dst = payload["drop_latlng"]
        return NormalizedRideImport(
            platform="ola",
            external_ride_id=str(payload["crn"]),
            origin=Coordinate(lat=src["lat"], lng=src["lng"]),
            destination=Coordinate(lat=dst["lat"], lng=dst["lng"]),
            destination_label=payload.get("drop_address", "Ola Destination"),
            vehicle_label=payload.get("cab_number"),
            verified_partner_api=self.is_configured(),
        )


class NammaYatriAdapter(RidePlatformAdapter):
    platform_name = "namma_yatri"
    region_scope = "India (Beckn / ONDC)"

    def parse_official_payload(self, payload: dict) -> NormalizedRideImport:
        start = payload["start_location"]
        end = payload["end_location"]
        return NormalizedRideImport(
            platform="namma_yatri",
            external_ride_id=str(payload["booking_id"]),
            origin=Coordinate(lat=start["lat"], lng=start["lon"]),
            destination=Coordinate(lat=end["lat"], lng=end["lon"]),
            destination_label=payload.get("destination_label", "Namma Yatri Destination"),
            vehicle_label=payload.get("vehicle_number"),
            verified_partner_api=self.is_configured(),
        )


class InternationalRideAdapter(RidePlatformAdapter):
    platform_name = "international"
    region_scope = "Global (Lyft / Bolt / Grab / FreeNow)"

    def parse_official_payload(self, payload: dict) -> NormalizedRideImport:
        return NormalizedRideImport(
            platform="international",
            external_ride_id=str(payload["ride_id"]),
            origin=Coordinate(**payload["origin"]),
            destination=Coordinate(**payload["destination"]),
            destination_label=payload.get("destination_label", "Ride Destination"),
            vehicle_label=payload.get("vehicle_label"),
            verified_partner_api=self.is_configured(),
        )


_ADAPTERS: dict[str, RidePlatformAdapter] = {
    "uber": UberAdapter(),
    "ola": OlaAdapter(),
    "namma_yatri": NammaYatriAdapter(),
    "international": InternationalRideAdapter(),
}


def get_ride_adapter(platform: str) -> RidePlatformAdapter:
    adapter = _ADAPTERS.get(platform.lower())
    if not adapter:
        raise ValueError(f"Unsupported ride platform: {platform}")
    return adapter


def list_supported_platforms() -> list[dict]:
    return [
        {
            "platform": name,
            "region_scope": adapter.region_scope,
            "partner_api_configured": adapter.is_configured(),
            "mode": "official_payload_import_adapter",
        }
        for name, adapter in _ADAPTERS.items()
    ]
