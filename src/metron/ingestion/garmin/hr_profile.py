"""Read Garmin's configured inputs independently of training zone approvals."""

from dataclasses import dataclass

from metron.ingestion.garmin.connect import decode
from metron.ingestion.garmin.personal import PilotError

PATH = "/biometric-service/heartRateZones/v2?generateDefaults=false"


@dataclass(frozen=True)
class Setting:
    bpm: int
    sport: str

    @property
    def source(self) -> str:
        return f"Garmin {self.sport} · fixed reference"


def configured_pair(data: bytes) -> tuple[Setting, Setting]:
    profiles = {}
    for item in decode(data, list):
        if not isinstance(item, dict):
            raise PilotError("invalid_hr_settings")
        sport = item.get("sport")
        if sport in ("RUNNING", "DEFAULT"):
            if sport in profiles and profiles[sport] != item:
                raise PilotError("conflicting_hr_settings")
            profiles[sport] = item

    def select(field: str) -> Setting:
        for sport in ("RUNNING", "DEFAULT"):
            value = profiles.get(sport, {}).get(field)
            if value is None:
                continue
            if type(value) is not int or not 0 < value <= 300:
                raise PilotError("invalid_hr_settings")
            return Setting(value, sport)
        raise PilotError("missing_hr_settings")

    resting = select("restingHeartRateUsed")
    maximum = select("maxHeartRateUsed")
    if resting.bpm >= maximum.bpm:
        raise PilotError("invalid_hr_range")
    return resting, maximum
