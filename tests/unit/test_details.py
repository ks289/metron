from datetime import UTC, datetime, timedelta

import pytest

from metron.ingestion.garmin import details, mapping

START = datetime(2025, 1, 1, tzinfo=UTC)
SUMMARY = mapping.map_session(dict(sport="running", start_time=START))


@pytest.mark.parametrize(
    ("base", "fraction", "result"),
    [
        (82, 0.5, 165),
        (0, 0, 0),
        (80, None, None),
        (None, 0, None),
        (True, 0, None),
        (80, 1, None),
        (80, -0.5, None),
        (float("inf"), 0, None),
    ],
    ids=[
        "fractional",
        "stationary",
        "no-fraction",
        "no-base",
        "boolean",
        "overflow",
        "negative",
        "infinite",
    ],
)
def test_cadence(base, fraction, result):
    record = details.convert(
        SUMMARY,
        dict(
            record_mesgs=[dict(cadence=base, fractional_cadence=fraction)],
            lap_mesgs=[
                dict(avg_running_cadence=base, avg_fractional_cadence=fraction, wkt_step_index=0)
            ],
        ),
    )
    assert record.samples[0][7] == result
    assert record.laps[0][-2:] == (0, result)


def test_order_gaps_and_missingness():
    samples = [dict(timestamp=START + timedelta(seconds=i), distance=i) for i in [1, 2, 2, 1, 5]]
    samples[0].update(heart_rate=0, speed=0, altitude=-5, power=0)
    samples[1].update(enhanced_speed=3, speed=2, enhanced_altitude=4)
    samples.append(dict(timestamp=START.replace(tzinfo=None)))
    record = details.convert(SUMMARY, dict(record_mesgs=samples))
    assert [r[2] for r in record.samples] == [1, 2, 2, 1, 5, None]
    assert record.samples[0][3:7] == (0, -5, None, 0)
    assert record.samples[1][3:5] == (3, 4)
    assert record.samples[-1][1] is None
    assert {r[4] for r in record.issues} == {
        "absent",
        "invalid",
        "fallback",
        "reversal",
        "reset",
        "duplicate",
        "gap",
    }
    assert ("sample", "heart_rate", 1, 5, "absent", "info") in record.issues


def test_timer_and_offset():
    events = [dict(event="other")] + [
        dict(event="timer", event_type=t, timestamp=START)
        for t in ("stop", "start", "stop_all", "unknown", "start", "start")
    ]
    record = details.convert(
        SUMMARY,
        dict(
            event_mesgs=events,
            activity_mesgs=[
                {},
                dict(timestamp=START, local_timestamp=START + timedelta(hours=15)),
                dict(timestamp=datetime(1989, 12, 31, tzinfo=UTC), local_timestamp=3600),
            ],
        ),
    )
    assert record.offset == 3600
    assert [r[1] for r in record.events] == list(range(1, 7))
    assert [r[-1] for r in record.events] == ["stop", "start", "stop", "unknown", "start", "start"]
    assert sorted((r[2], r[3], r[4]) for r in record.issues) == [
        (0, 0, "unpaired"),
        (3, 3, "unsupported"),
        (4, 5, "unpaired"),
    ]
