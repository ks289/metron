from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from metron.ingestion.garmin.mapping import MappingError, map_session


def test_scaled_fields_and_missingness() -> None:
    start = datetime(2025, 1, 1, 1, tzinfo=timezone(timedelta(hours=1)))
    summary = map_session(
        dict(
            sport="running",
            start_time=start,
            total_timer_time=61,
            total_elapsed_time=60,
            total_distance=0,
            total_ascent=0,
            total_descent=-1,
            avg_heart_rate=0,
            max_heart_rate=185,
            enhanced_avg_speed=float("inf"),
            avg_speed=3.125,
            max_speed=float("nan"),
            avg_running_cadence=82,
            avg_fractional_cadence=0.5,
            max_running_cadence=95,
            max_fractional_cadence=1,
            workout_rpe=50,
            workout_feel=0,
        )
    )
    assert summary.start_at_utc == datetime(2025, 1, 1, tzinfo=UTC)
    assert summary.distance_m == summary.elevation_gain_m == summary.workout_feel_raw == 0
    assert summary.avg_speed_m_s == 3.125 and summary.max_speed_m_s is None
    assert summary.avg_hr_bpm is None and summary.max_hr_bpm == 185
    assert summary.avg_cadence_steps_min == 165 and summary.max_cadence_steps_min is None
    assert summary.workout_rpe_raw == 50 and summary.moving_duration_s is None
    notes = {(n.field, n.code) for n in summary.field_notes}
    assert {
        ("avg_speed_m_s", "fallback"),
        ("elapsed_duration_s", "conflicting"),
        ("moving_duration_s", "not_fetched"),
        ("elevation_loss_m", "invalid"),
    } <= notes
    assert {k for k, v in summary.model_dump().items() if v is None} <= {k for k, _ in notes}


@pytest.mark.parametrize(
    ("sport", "reason"), [("cycling", "unsupported_sport"), ("running", "invalid_start")]
)
def test_invalid_session(sport: str, reason: str) -> None:
    with pytest.raises(MappingError, match=reason):
        map_session(dict(sport=sport, start_time=datetime(2025, 1, 1)))


def test_reject_unsafe_archive_lookup(tmp_path: Path) -> None:
    from metron.persistence.archive import ArchiveError, object_path, read_verified

    digest = "a" * 64
    for checksum, name in (
        ("../outside", "../outside"),
        (digest, "wrong"),
        (digest, str(object_path(digest))),
    ):
        with pytest.raises(ArchiveError, match="invalid_object"):
            read_verified(tmp_path, name, checksum, 2, limit=1)
