"""Read-only weekly sensitivity study. Run against a restored Metron archive."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from math import isclose
from statistics import correlation, median

from metron.analytics import long_runs
from metron.api import trends
from metron.api.sessions import catalogue
from metron.domain import trends as calendar
from metron.domain.training_summary import DAY, start_of
from metron.persistence import load
from metron.persistence.database import Database


@dataclass(frozen=True)
class Week:
    end: date
    rpe: float | None
    trimp: float | None
    timer: float | None
    profiles: tuple[int, ...]

    @property
    def paired(self):
        return self.rpe is not None and self.trimp is not None


@dataclass(frozen=True)
class Comparison:
    week: Week
    rpe: float
    trimp: float
    reference_dates: tuple[date, ...]

    def score(self, perceived_weight: float = 0.5) -> float:
        return self.rpe * perceived_weight + self.trimp * (1 - perceived_weight)


def compare(weeks: list[Week], width: int = 12) -> dict[date, Comparison]:
    results = {}
    for index, week in enumerate(weeks):
        if week.rpe is None or week.trimp is None:
            continue
        previous = weeks[max(0, index - width) : index]
        eligible = [
            w
            for w in previous
            if w.paired and (not week.profiles or not w.profiles or w.profiles == week.profiles)
        ]
        versions = {rev for w in eligible for rev in w.profiles}
        if len(eligible) < 8 or len(versions) > 1:
            continue
        rpe = median(w.rpe for w in eligible if w.rpe is not None)
        trimp = median(w.trimp for w in eligible if w.trimp is not None)
        if rpe and trimp:
            results[week.end] = Comparison(
                week, 100 * week.rpe / rpe, 100 * week.trimp / trimp, tuple(w.end for w in eligible)
            )
    return results


def collect(owner, db, as_of, timezone):
    cat = catalogue(db, owner)
    rows = [r for r in cat.recordings.values() if r.local_date and r.local_date <= as_of]
    contributions = trends.contributions(db, cat, rows, load.history(db))
    history = trends.calculate_history(owner, db, as_of, timezone)
    print("Recording coverage", Counter(v.trimp.reason or "complete" for v in contributions))
    for metric in ("rpe", "trimp"):
        recorded = sum(getattr(v, metric).value or 0 for v in contributions)
        daily = sum(day.value or 0 for day in history[metric].values())
        if not isclose(recorded, daily):
            raise ValueError("Recording and calendar totals disagree")
        print(metric, round(daily, 2))
    flags = defaultdict(set)
    for scope, item in long_runs.catalogue(db, cat, as_of).values():
        end = start_of(scope.day, "week") + 6 * DAY
        if item.race:
            flags[end].add("race")
        elif item.reasons:
            flags[end].add("long")
        if scope.purpose in {"Intervals", "Tempo", "Progression"}:
            flags[end].add("quality purpose")
    weeks = []
    end = start_of(as_of, "week") - DAY
    while end - 6 * DAY >= min(history["timer"]):
        span = calendar.trailing(end, 7)
        points = {
            key: calendar.aggregate(history[key], span, as_of) for key in ("rpe", "trimp", "timer")
        }

        values = {
            key: point.value if calendar.mean(point) is not None else None
            for key, point in points.items()
        }
        weeks.append(
            Week(end, values["rpe"], values["trimp"], values["timer"], points["trimp"].profiles)
        )
        end -= 7 * DAY
    weeks.reverse()
    print("Coverage (RPE, TRIMP)", Counter((w.rpe is not None, w.trimp is not None) for w in weeks))
    for paired in (True, False):
        group = [w for w in weeks if w.paired == paired]
        print("Paired", paired, len(group), Counter(tag for w in group for tag in flags[w.end]))
    return weeks


def sensitivity(base, variant):
    dates = sorted(base.keys() & variant.keys())
    a, b = ([series[d] for d in dates] for series in (base, variant))
    if len(a) < 2 or min(len(set(a)), len(set(b))) < 2:
        return {"common": len(a)}
    switches = sum((x >= 100) != (y >= 100) for x, y in zip(a, b, strict=True))
    return {
        "common": len(a),
        "rank": round(correlation(a, b, method="ranked"), 4),
        "crossings": switches,
        "max_change": round(max(abs(x - y) for x, y in zip(a, b, strict=True)), 2),
    }


def report(weeks):
    results = compare(weeks)
    base = {d: r.score() for d, r in results.items()}
    recent = {w.end for w in weeks[-12:]}
    print("Full weeks, scored, recent scored", len(weeks), len(base), len(recent & base.keys()))
    for weight in (0.25, 0.75):
        print(
            "RPE weight",
            weight,
            sensitivity(base, {d: r.score(weight) for d, r in results.items()}),
        )
    for width in (8, 16):
        alternative = compare(weeks, width)
        print(
            "Window",
            width,
            len(alternative),
            sensitivity(base, {d: r.score() for d, r in alternative.items()}),
        )
    for name, getter in (
        ("RPE", lambda r: r.rpe),
        ("TRIMP", lambda r: r.trimp),
        ("seconds", lambda r: r.week.timer),
    ):
        other = {d: getter(r) for d, r in results.items() if getter(r) is not None}
        print(name, "rank", sensitivity(base, other).get("rank"))
    timers = {w.end: w.timer for w in weeks}
    relative_time = {}
    for day, row in results.items():
        times = [timers[d] for d in row.reference_dates]
        if row.week.timer is not None and None not in times and median(times):
            relative_time[day] = 100 * row.week.timer / median(times)
    print("Relative time rank", sensitivity(base, relative_time))

    divergent = [r for r in results.values() if (r.rpe - 100) * (r.trimp - 100) < 0]
    print("Opposing", len(divergent), "recent", sum(r.week.end in recent for r in divergent))
    if divergent:
        print("Largest disagreement", max(divergent, key=lambda r: abs(r.rpe - r.trimp)))
    pairs = [
        (a, b)
        for a, b in combinations(results.values(), 2)
        if a.week.timer and b.week.timer and abs(a.week.timer / b.week.timer - 1) <= 0.01
    ]
    if pairs:
        print("Similar time", max(pairs, key=lambda pair: abs(pair[0].score() - pair[1].score())))
    for day in sorted(recent & base.keys()):
        row = results[day]
        print(
            day,
            "RPE, TRIMP, composite",
            round(row.rpe, 1),
            round(row.trimp, 1),
            round(row.score(), 1),
        )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--timezone", required=True)
    args = parser.parse_args()
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        report(collect(owner, db, args.as_of, args.timezone))
