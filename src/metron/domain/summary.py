"""Typed recording facts. Field notes explain unavailable and non-default values."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class FieldNote(BaseModel):
    model_config = ConfigDict(frozen=True)
    field: str
    code: Literal["absent", "unsupported", "invalid", "conflicting", "not_fetched", "fallback"]
    source_field: str


class Summary(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")
    sport: Literal["running"]
    start_at_utc: datetime
    subtype: str | None
    indoor: bool | None
    distance_m: float | None
    timer_duration_s: float | None
    elapsed_duration_s: float | None
    moving_duration_s: float | None
    avg_hr_bpm: int | None
    max_hr_bpm: int | None
    avg_speed_m_s: float | None
    max_speed_m_s: float | None
    elevation_gain_m: float | None
    elevation_loss_m: float | None
    avg_cadence_steps_min: float | None
    max_cadence_steps_min: float | None
    workout_rpe_raw: float | None
    workout_feel_raw: float | None
    field_notes: tuple[FieldNote, ...]
