"""M-018 Gate A sensitivity study. Corrections never leave memory."""

from argparse import ArgumentParser
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter

from experiments.race_shape import Effort, Reviews, close, collect, eligible, estimate, families
from experiments.shape_windows import DURATIONS, fastest
from metron.api.intensity import streams
from metron.api.sessions import catalogue
from metron.domain import sessions
from metron.domain.training_insights import Prescription
from metron.persistence import annotations
from metron.persistence.database import Database


class Override(BaseModel, extra="forbid"):
    activity: UUID
    processing: UUID
    laps: list[int] = Field(min_length=1)
    seconds: int = Field(gt=0)
    pace: float = Field(gt=0, allow_inf_nan=False)


def validate(change, row, laps):
    active = [lap for lap in laps if lap[4] == "active"]
    if (
        row.id != change.activity
        or row.processing != change.processing
        or row.listing_environment != "treadmill"
        or [lap[0] for lap in active] != change.laps
        or any(
            timer != change.seconds or timer != elapsed or not metres
            for _, timer, elapsed, metres, _ in active
        )
    ):
        raise ValueError("Review the selected recording, revision and active intervals")
    return active


def corrected(change, row, laps):
    work = validate(change, row, laps)
    seconds = sum(t for _, t, *_ in work)
    recorded = sum(lap[3] for lap in work)
    total = sum(lap[3] for lap in laps)
    implied = 1000 * seconds / change.pace
    print(
        "work",
        row.local_date,
        "lap pace",
        seconds * 1000 / recorded,
        "work metres",
        recorded,
        implied,
        "activity",
        row.summary.distance_m,
        "lap sum",
        total,
        "residual after",
        total - recorded + implied - row.summary.distance_m,
    )
    return seconds, implied


def treadmill(db, cat, changes, blocked):
    rows = [r for r in cat.recordings.values() if r.listing_environment == "treadmill"]
    samples, events = streams(db, [r.processing for r in rows])
    seen = set()
    raw = []
    adjusted = []
    checked = {}
    for row in rows:
        uid = cat.owner_ids.get(row.id, row.id)
        if uid in blocked or not row.local_date:
            continue
        if uid in seen:
            raise ValueError("Ambiguous treadmill session")
        seen.add(uid)
        rpe = sessions.effort(
            annotations.current(db, row.id).rpe, row.summary.workout_rpe_raw, None
        ).effective
        if not rpe or rpe < 5:
            continue
        processing = row.processing
        spans = db.execute(
            """SELECT seq,timer_s,elapsed_s,distance_m,intensity,start_at
          FROM metron.metron.activity_lap WHERE processing_id=? ORDER BY seq""",
            [processing],
        ).fetchall()
        change = changes.get(row.id)
        if change:
            checked[row.id] = corrected(change, row, [s[:5] for s in spans])
        # A fixed window must fit inside one work lap when rests are identified.
        parts = [s for s in spans if s[4] == "active"]
        series = samples[processing]
        if parts:
            chunks = [
                [a for a in series if a.at and 0 <= (a.at - s[5]).total_seconds() <= s[1]]
                for s in parts
            ]
        else:
            chunks = [series]
        best = {}
        for chunk in chunks:
            values = fastest(
                chunk, events[processing], row.summary.timer_duration_s, DURATIONS.values()
            )
            for length, point in values.items():
                if length not in best or point[0] < best[length][0]:
                    best[length] = point
        print(
            "indoor",
            row.local_date,
            "RPE",
            rpe,
            "windows",
            [(t, round(p), round(h)) for t, (p, h) in best.items()],
        )
        for length, (pace, hr) in best.items():
            p = Prescription(
                "continuous", "treadmill", "sample_distance", (length,), "seconds", (), "unknown"
            )
            effort = Effort(row.id, row.local_date, p, pace, hr, rpe, length)
            raw.append(effort)
            adjusted.append(replace(effort, pace=change.pace) if change else effort)
    if checked.keys() != changes.keys():
        raise ValueError("Unmatched correction")
    return raw, adjusted, checked


def adjust_work(efforts, corrections):
    result = []
    for e in efforts:
        if e.uid in corrections:
            seconds, metres = corrections[e.uid]
            p = e.prescription
            if seconds != e.seconds or p.work_unit != "metres" or p.environment != "treadmill":
                raise ValueError("Workout differs from corrected set")
            e = replace(
                e,
                pace=1000 * seconds / metres,
                prescription=replace(p, work=(metres / len(p.work),) * len(p.work)),
            )
        result.append(e)
    return result


def pooled(rows):
    # Neutralise the environment label for matching only. Same filters and recency
    # weight on both surfaces. One row per session at the target duration.
    return sorted(
        [
            replace(e, prescription=replace(e.prescription, environment="pooled"))
            if e.prescription.environment in ("outdoor", "street", "treadmill")
            else e
            for e in rows
        ],
        key=lambda e: (e.day, e.uid),
    )


def report(races, end, work, windows, raw, adjusted, checked):
    indoor = {r.uid for r in raw}
    fixed = adjust_work(work, checked)
    if not checked.keys() <= {e.uid for e in fixed}:
        raise ValueError("Missing structured correction")
    timed = pooled(
        replace(
            e,
            prescription=replace(
                e.prescription,
                work=(e.seconds / len(e.prescription.work),) * len(e.prescription.work),
                work_unit="seconds",
                pace_basis="timed",
            ),
        )
        for e in fixed
        if e.prescription.shape == "repeats" and e.day <= end
    )
    for e in timed:
        if e.uid in checked:
            print(
                "timed",
                e.day,
                e.pace,
                e.hr,
                e.rpe,
                e.prescription,
                "prior matches",
                [str(b.day) for b in timed if b.day < e.day and close(e, b) and close(b, e)],
            )
    for e in fixed:
        if e.prescription.environment == "treadmill":
            print("set", e.day, e.seconds, e.hr, e.rpe, e.prescription)
    for d, length in DURATIONS.items():
        a = eligible(races, end, d)[0]
        for weighted in (False, True):
            print("target", d, weighted)
            for name, items in (("recorded", work), ("corrected", fixed), ("timed", timed)):
                print("strict", name, estimate(pooled(items), a, end, d, weighted))
            for name, extra in (("outside", []), ("recorded", raw), ("corrected", adjusted)):
                subset = pooled(
                    e
                    for e in windows + extra
                    if e.seconds == length and e.rpe >= 5 and e.day <= end
                )
                groups = families(subset, a.event_day, end, d, weighted)
                matched = [e for _, g in groups for e in g]
                print(
                    name,
                    estimate(subset, a, end, d, weighted),
                    "families",
                    len(groups),
                    "indoor",
                    [str(e.day) for e in matched if e.uid in indoor],
                    "recent",
                    sum((end - e.day).days < 28 for e in matched),
                )
                if name == "corrected" and groups:
                    values = [
                        estimate([r for r in subset if r.uid != e.uid], a, end, d, weighted)
                        for e in matched
                    ]
                    valid = [x for x in values if x]
                    print(
                        "drop",
                        len(valid),
                        len(values),
                        min(valid, default=None),
                        max(valid, default=None),
                    )


def main():
    parser = ArgumentParser()
    parser.add_argument("reviews", type=Path)
    parser.add_argument("paces", type=Path)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    reviews = Reviews.model_validate_json(args.reviews.read_bytes())
    overrides = TypeAdapter(list[Override]).validate_json(args.paces.read_bytes())
    changes = {c.activity: c for c in overrides}
    if reviews.truncated or len(changes) != len(overrides):
        parser.error("Incomplete reviews or duplicate override")
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        cat = catalogue(db, owner)
        blocked = {cat.owner_ids.get(r.activity_id, r.activity_id) for r in reviews.items}
        blocked.update(
            cat.owner_ids.get(r.id, r.id)
            for r in cat.recordings.values()
            if r.base_purpose.effective in ("Race", "Time trial")
        )
        raw, adjusted, checked = treadmill(db, cat, changes, blocked)
        work, windows = collect(db, owner, reviews.items)
        report(reviews.items, args.through, work, windows, raw, adjusted, checked)


if __name__ == "__main__":
    main()
