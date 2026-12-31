from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from experiments.race_shape import BANDS, DAY, Effort, families
from experiments.shape_windows import DURATIONS, fastest

from metron.domain.intensity import Event, Sample
from metron.domain.training_insights import Prescription


@pytest.fixture
def efforts():
    start = date(2026, 6, 1)
    prescription = Prescription(
        "continuous", "outdoor", "sample_distance", (300,), "seconds", (), "unknown"
    )
    return [
        Effort(
            UUID(int=i), start + offset * DAY, prescription, 240 if offset < 0 else 228, 160, 6, 300
        )
        for i, offset in enumerate([-70, -1, 1, 70])
    ]


@pytest.mark.parametrize("weighted", [False, True])
def test_independent_efforts_across_cutoff(efforts, weighted):
    race = date(2026, 6, 1)

    def ratios(rows):
        return [r for r, _ in families(rows, race, race + 70 * DAY, 3000, weighted)]

    assert ratios(efforts) == pytest.approx([0.95])
    assert not ratios([*efforts[:-1], replace(efforts[-1], day=race + 71 * DAY)])
    for replacement in (
        efforts[0],
        replace(efforts[1], hr=166),
        replace(efforts[1], rpe=8),
        replace(efforts[1], day=race),
        replace(efforts[1], day=race + 71 * DAY),
    ):
        assert not ratios([efforts[0], replacement, *efforts[2:]])
    stale = [replace(efforts[0], day=race - 71 * DAY), *efforts[1:]]
    assert bool(ratios(stale)) == weighted


def test_continuous_windows_stay_inside_one_timer_span():
    assert all(BANDS[d][0] <= length <= BANDS[d][1] for d, length in DURATIONS.items())
    start = datetime(2026, 1, 1, tzinfo=UTC)
    samples = [Sample(start + timedelta(seconds=i), 4, 150, distance_m=i * 4) for i in range(10)]
    events = [
        Event(samples[i].at, s) for i, s in [(0, "start"), (4, "stop"), (5, "start"), (9, "stop")]
    ]
    assert fastest(samples, events, 8, [4, 6]) == {4: (250, 150)}
    assert fastest(samples[1:-1], events, 8, [4]) == {}


def test_three_methods_use_only_eligible_anchors(efforts):
    from experiments.race_shape import eligible, estimate, sensitivity, table

    from metron.persistence.performance import Result

    race = date(2026, 6, 1)
    anchor = Result(
        event_day=race,
        event_name="Fixture",
        finish_ms=720000,
        distance_mm=3000000,
        kind="race",
        timing="chip",
        effort="Maximal",
        relevance="Representative",
        revision=1,
        result_id=UUID(int=9),
        saved_at=datetime(2026, 6, 2, tzinfo=UTC),
    )
    races = [
        anchor,
        anchor.model_copy(update={"effort": "Hard"}),
        anchor.model_copy(update={"event_day": race + 100 * DAY}),
    ]
    cutoff = race + 70 * DAY
    assert eligible(races, cutoff, 3000) == [anchor]
    assert estimate(efforts, anchor, cutoff, 3000, True) == pytest.approx(684)
    assert estimate(efforts, anchor, cutoff - DAY, 3000, True) is None
    table(efforts, races, cutoff)
    sensitivity(efforts, efforts, races, cutoff)


def test_indoor_correction_is_scoped_and_reversible(efforts):
    from types import SimpleNamespace

    from experiments.indoor_shape import Override, adjust_work, corrected

    e = efforts[0]
    original = replace(
        e,
        prescription=Prescription(
            "repeats", "treadmill", "lap", (600, 600), "metres", (60,), "moving"
        ),
    )
    row = SimpleNamespace(
        id=e.uid,
        processing=UUID(int=12),
        listing_environment="treadmill",
        local_date=e.day,
        summary=SimpleNamespace(distance_m=1500),
    )
    change = Override(activity=e.uid, processing=row.processing, laps=[1, 3], seconds=150, pace=200)
    laps = [(1, 150, 150, 600, "active"), (2, 60, 60, 100, "rest"), (3, 150, 150, 600, "active")]
    correction = corrected(change, row, laps)
    assert correction == (300, 1500)
    fixed, other = adjust_work([original, efforts[1]], {e.uid: correction})
    assert other is efforts[1]
    assert fixed.pace == 200
    assert fixed.prescription == replace(original.prescription, work=(750, 750))
    assert original.prescription.work == (600, 600)
    assert row.summary.distance_m == 1500
    for update in (dict(processing=UUID(int=11)), dict(laps=[1, 2, 3]), dict(seconds=151)):
        with pytest.raises(ValueError, match="Review"):
            corrected(change.model_copy(update=update), row, laps)
    with pytest.raises(ValueError, match="differs"):
        adjust_work([original], {e.uid: (301, 1500)})


def test_surface_does_not_change_weight(efforts):
    from experiments.indoor_shape import pooled

    race = date(2026, 6, 1)
    mixed = [*efforts]
    last = mixed[-1]
    mixed[-1] = replace(
        last, prescription=replace(last.prescription, environment="treadmill"), pace=240
    )
    assert not families(mixed, race, race + 70 * DAY, 3000, False)
    assert families(pooled(mixed), race, race + 70 * DAY, 3000, False)[0][0] == pytest.approx(
        234 / 240
    )


def test_dated_evidence_respects_surface_parity_and_exclusions():
    from metron.performance.shape import Effort as Observation
    from metron.performance.shape import build

    end = date(2026, 12, 31)
    latest = Observation(
        id=UUID(int=3),
        session=UUID(int=4),
        day=end,
        environment="treadmill",
        seconds=(480,) * 3,
        recovery=(120, 120),
        pace=230,
        hr=165,
        rpe=7,
        corrected=True,
    )
    prior = latest.model_copy(
        update=dict(
            id=UUID(int=5),
            session=UUID(int=6),
            day=end - DAY,
            environment="outdoor",
            hr=160,
            rpe=6,
            pace=241,
        )
    )
    pair = [prior, latest]
    rows = build(end, [], pair, set()).rows
    assert len(rows) == 6 and rows[4].change == -11 and rows[4].anchor is None
    assert rows[5].latest is None and rows[0].latest is None
    assert build(end - DAY, [], pair, set()).rows[4].latest == prior
    assert build(end, [], pair, {f"pair:{latest.session}:{prior.session}"}).rows[4].previous is None
    for change in (
        dict(hr=None),
        dict(hr=159),
        dict(rpe=5),
        dict(recovery=(50, 50)),
        dict(session=latest.session),
    ):
        assert (
            build(end, [], [latest, prior.model_copy(update=change)], set()).rows[4].change is None
        )


def test_history_uses_dated_anchors_and_keeps_goals_independent():
    from metron.performance.reference import Mark
    from metron.performance.shape import build
    from metron.persistence.performance import Result

    day = date(2026, 7, 12)
    first = Result(
        event_day=day - 28 * DAY,
        event_name="Fixture",
        finish_ms=1200000,
        distance_mm=5000000,
        kind="race",
        timing="chip",
        effort="Maximal",
        relevance="Representative",
        revision=1,
        result_id=UUID(int=1),
        saved_at=datetime(2026, 7, 15, tzinfo=UTC),
    )
    results = [
        first,
        first.model_copy(update=dict(event_day=day, finish_ms=1170000, result_id=UUID(int=2))),
        first.model_copy(
            update=dict(event_day=day + DAY, finish_ms=1100000, result_id=UUID(int=3))
        ),
    ]
    rows = build(day, results, [], set(), Mark(5000, 1150)).rows
    r = rows[2]
    assert r.best == results[1] and r.four_week_delta_s == -30
    assert [p.reference_s for p in r.history] == [1200] * 4 + [1170]
    assert r.goal.deficit == 4 and rows[3].goal.target_s is None
    assert r.model_dump(exclude={"goal"}) == build(day, results, [], set()).rows[2].model_dump(
        exclude={"goal"}
    )
