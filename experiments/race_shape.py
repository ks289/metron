"""Offline M-018 prototype. No forecasts or writes to the application store."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from itertools import batched
from math import log
from pathlib import Path
from statistics import median
from uuid import UUID

from pydantic import BaseModel

from experiments.shape_windows import DURATIONS, collect_windows
from metron.analytics import workout_comparison as workouts
from metron.api.sessions import catalogue
from metron.domain import zone_recency
from metron.domain.training_insights import Prescription, similarity
from metron.performance.reference import LADDER, equivalent
from metron.persistence import performance
from metron.persistence.database import Database

DAY = timedelta(days=1)
# Mean work seconds per bout. Long sustained work must be continuous.
BANDS = dict(
    zip(
        LADDER,
        [(45, 180), (90, 300), (150, 480), (240, 1500), (480, 3600), (2400, 10800)],
        strict=True,
    )
)


class Reviews(BaseModel):
    items: list[performance.Result]
    truncated: bool


@dataclass(frozen=True)
class Effort:
    uid: UUID
    day: date
    prescription: Prescription
    pace: float
    hr: float
    rpe: float
    seconds: float
    fallback: bool = False

    def fits(self, distance: float) -> bool:
        low, high = BANDS[distance]
        count = len(self.prescription.work)
        return low <= self.seconds / count <= high and (distance != 42195 or count == 1)


def collect(db, owner, races):
    cat = catalogue(db, owner)
    excluded = Counter()
    linked = {r.activity_id for r in races if r.activity_id}
    blocked = {cat.owner_ids.get(uid, uid) for uid in linked}
    # Use recorded structure, not labels informed by race benchmarks.
    for uid, row in cat.recordings.items():
        purpose = row.base_purpose
        if purpose.effective in ("Race", "Time trial"):
            blocked.add(cat.owner_ids.get(uid, uid))
        elif row.analysis and row.analysis.structure.shape == "repeats":
            purpose = replace(purpose, effective="Intervals")
        cat.recordings[uid] = replace(row, purpose=purpose)
    prepared = []
    for uid in cat.recordings:
        if cat.owner_ids.get(uid, uid) != uid:
            excluded["group_member"] += 1
        elif uid in blocked:
            excluded["event"] += 1
        elif item := workouts.prepare(db, cat, uid):
            prepared.append(item)
        else:
            excluded["structure"] += 1
    efforts = []
    for group in batched(prepared, 20, strict=False):
        measures = workouts.executions(db, cat, list(group))
        for item in group:
            row = item.row
            e, _ = measures[item.anchor]
            p = item.prescription
            fallback = p.environment == "unknown"
            if fallback:
                p = replace(p, environment=row.listing_environment or "unknown")
            if not row.local_date or not e.pace_s_km or not e.work_s or p.pace_basis == "unknown":
                excluded["measurement"] += 1
            elif not e.hr or not e.rpe:
                excluded["missing_effort"] += 1
            elif e.rpe < 5:
                excluded["low_effort"] += 1
            else:
                efforts.append(
                    Effort(row.id, row.local_date, p, e.pace_s_km, e.hr, e.rpe, e.work_s, fallback)
                )
    print("recordings", len(cat.recordings), "workouts", len(efforts), "excluded", dict(excluded))
    windows = []
    for row, length, pace, hr, rpe in collect_windows(db, cat, blocked):
        p = Prescription(
            "continuous", "outdoor", "sample_distance", (length,), "seconds", (), "unknown"
        )
        windows.append(Effort(row.id, row.local_date, p, pace, hr, rpe, length))
    return tuple(sorted(group, key=lambda e: (e.day, e.uid)) for group in (efforts, windows))


@lru_cache(maxsize=65536)
def close(a: Effort, b: Effort) -> bool:
    if abs(a.hr - b.hr) > 5 or abs(a.rpe - b.rpe) > 1:
        return False
    match = similarity(a.prescription, b.prescription)
    return bool(match and match.close)


def eligible(races, cutoff, distance):
    return sorted(
        (
            r
            for r in races
            if r.event_day <= cutoff
            and r.relevance == "Representative"
            and r.effort == "Maximal"
            and r.timing != "unknown"
        ),
        key=lambda r: (abs(log(r.mark().distance_m / distance)), -r.event_day.toordinal()),
    )


def centre(group, day, weighted):
    if not weighted:
        return median(e.pace for e in group)
    stats = zone_recency.summarise(((e.day, e.pace) for e in group), day, half_life_days=120)
    assert stats
    return stats.quartiles[1]


def families(efforts, anchor, end, distance, weighted, minimum=2):
    # Newest template first. Require mutual compatibility across the whole family.
    pool = [
        e
        for e in efforts
        if e.fits(distance)
        and e.day <= end
        and e.day != anchor
        and (weighted or (0 < (anchor - e.day).days <= 70 or 0 <= (end - e.day).days < 70))
    ]
    used = set()
    result = []
    for template in reversed(pool):
        if template.uid in used or template.day < anchor:
            continue
        group = [template]
        members = {template.uid}
        for e in reversed(pool):
            if (
                e.uid not in members
                and e.uid not in used
                and all(close(e, b) and close(b, e) for b in group)
            ):
                group.append(e)
                members.add(e.uid)
        before = [e for e in group if e.day < anchor]
        after = [e for e in group if e.day > anchor]
        if min(len(before), len(after)) >= minimum:
            used.update(e.uid for e in group)
            result.append(
                (centre(after, end, weighted) / centre(before, anchor - DAY, weighted), group)
            )
    return result


def estimate(efforts, anchor, end, distance, weighted, minimum=2):
    groups = families(efforts, anchor.event_day, end, distance, weighted, minimum)
    if not groups:
        return None
    return equivalent(anchor.mark(), distance).time_s * median(ratio for ratio, _ in groups)


def table(efforts, races, end):
    for d in LADDER:
        choices = eligible(races, end, d)
        if not choices:
            print(d, "no maximal anchor")
            continue
        a = choices[0]
        print(
            d,
            "references",
            [(r.event_day.isoformat(), round(equivalent(r.mark(), d).time_s)) for r in choices],
        )
        for weighted in (False, True):
            values = [estimate(efforts, a, end, d, weighted, m) for m in (1, 2, 3)]
            groups = families(efforts, a.event_day, end, d, weighted)
            omit = [
                estimate([x for x in efforts if x.uid != e.uid], a, end, d, weighted)
                for _, group in groups
                for e in group
            ]
            print(
                "weighted" if weighted else "70d",
                "1/2/3",
                values,
                "drop",
                omit,
                "fit_only",
                estimate([x for x in efforts if not x.fallback], a, end, d, weighted),
            )
            for ratio, group in groups:
                print(
                    "family",
                    ratio,
                    [(str(e.day), round(e.pace, 1), round(e.hr), e.rpe) for e in group],
                )
            if len(choices) > 1:
                print("alternate", estimate(efforts, choices[1], end, d, weighted))
        sample = [e for e in efforts if e.fits(d) and 0 <= (end - e.day).days < 70]
        print(
            "recent work",
            len(sample),
            [
                (
                    str(e.day),
                    len(e.prescription.work),
                    round(e.seconds),
                    round(e.pace),
                    round(e.hr),
                    e.rpe,
                )
                for e in sample[-3:]
            ],
        )


def replay(db, efforts, races, windows):
    for race in races:
        d = race.mark().distance_m
        for offset in (7, 1):
            end = race.event_day - offset * DAY
            known = performance.through(db, end, datetime.combine(end, time.max, UTC))
            print("cutoff", end, "known", len(known))
            for joint in (False, True):
                previous = [
                    r
                    for r in races
                    if r.event_day <= end and (not joint or (race.event_day - r.event_day).days > 7)
                ]
                maximal = eligible(previous, end, d)
                print(
                    "joint" if joint else "single",
                    "prior",
                    len(previous),
                    "reference only",
                    [(round(equivalent(r.mark(), d).time_s), r.effort) for r in previous],
                )
                if maximal:
                    print(
                        "adjustments",
                        [estimate(efforts, maximal[0], end, d, w) for w in (False, True)],
                    )

                    control = [e for e in windows if e.rpe >= 5 and e.seconds == DURATIONS[d]]
                    print(
                        "window replay",
                        [estimate(control, maximal[0], end, d, w) for w in (False, True)],
                    )


def main():
    parser = ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    reviews = Reviews.model_validate_json(args.results.read_bytes())
    if reviews.truncated:
        parser.error("complete review history required")
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        efforts, windows = collect(db, owner, reviews.items)
        table(efforts, reviews.items, args.through)
        replay(db, efforts, reviews.items, windows)
        sensitivity(efforts, windows, reviews.items, args.through)


def sensitivity(efforts, windows, races, end):
    for d in LADDER:
        anchors = eligible(races, end, d)
        if not anchors:
            continue
        day = anchors[0].event_day
        pool = [e for e in efforts if e.fits(d) and e.day <= end]
        pairs = [(a, b) for a in pool if a.day < day for b in pool if b.day > day]
        matched = [
            (a, b)
            for a, b in pairs
            if (m := similarity(a.prescription, b.prescription)) and m.close
        ]
        print("pairs", d, len(pairs), len(matched), sum(close(a, b) for a, b in matched))
        for floor in (5, 3):
            subset = [
                e for e in windows if e.seconds == DURATIONS[d] and e.rpe >= floor and e.day <= end
            ]
            recent = [e for e in subset if (end - e.day).days < 70]
            if recent:
                best = min(recent, key=lambda e: e.pace)
                print(
                    "observed",
                    d,
                    floor,
                    len(recent),
                    best.day,
                    round(best.pace, 1),
                    round(best.hr),
                    best.rpe,
                )
            for w in (False, True):
                groups = families(subset, day, end, d, w)
                if groups:
                    print(
                        "fresh",
                        d,
                        floor,
                        w,
                        [
                            round(r, 4)
                            for r, g in groups
                            if (end - max(e.day for e in g)).days <= 28
                        ],
                    )
                    print(
                        "window",
                        d,
                        floor,
                        w,
                        len(groups),
                        [round(x, 4) for x, _ in groups],
                        [estimate(subset, anchors[0], end, d, w, n) for n in (2, 3)],
                    )
                    print(
                        "dates",
                        [
                            (str(min(e.day for e in g)), str(max(e.day for e in g)), len(g))
                            for _, g in groups
                        ],
                    )
                    drops = [
                        estimate(
                            [x for x in subset if x.uid != e.uid],
                            anchors[0],
                            end,
                            d,
                            w,
                        )
                        for _, g in groups
                        for e in g
                    ]
                    valid = [x for x in drops if x]
                    print(
                        "drops",
                        len(valid),
                        len(drops),
                        min(valid, default=None),
                        max(valid, default=None),
                    )


if __name__ == "__main__":
    main()
