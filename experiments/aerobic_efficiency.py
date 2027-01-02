"""Read-only M-022 sensitivity run on a private archive restore."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from time import perf_counter

from metron.analytics import efficiency
from metron.api.sessions import catalogue
from metron.domain import efficiency as rules
from metron.persistence.database import Database


def split(points, span, environment, terrain):
    return (
        [
            p
            for p in points
            if start <= p.day <= end and p.environment == environment and p.terrain == terrain
        ]
        for start, end in (
            (span.previous_first, span.recent_first - timedelta(days=1)),
            (span.recent_first, span.through),
        )
    )


def run(through):
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        cat = catalogue(db, owner)
        started = perf_counter()
        points, rejected = efficiency.collect(db, cat, through, date.min, (900, 1200, 1800))
        print(
            "recordings",
            len(cat.recordings),
            "seconds",
            round(perf_counter() - started, 2),
            flush=True,
        )
        for window, observations in points.items():
            print(
                "window",
                window,
                "by environment+terrain",
                dict(Counter((p.environment, p.terrain) for p in observations)),
                "rejected",
                dict(rejected[window]),
                "paired_hours",
                round(sum(p.window.paired_s for p in observations) / 3600, 1),
                "with_overrides",
                sum(p.override_revision is not None for p in observations),
                flush=True,
            )
            for days in (28, 56, 84):
                span = rules.periods(through, days)
                for env, terrain in (
                    ("outdoor", "lower_climbing"),
                    ("outdoor", "rolling"),
                    ("outdoor", "unknown"),
                    ("treadmill", "treadmill"),
                ):
                    old, new = split(observations, span, env, terrain)
                    for width in (5, 10):
                        bands = rules.summaries(old, new, "hr", width)
                        curves = rules.shared_curves(old, new, "hr", width)
                        # Removal by run reveals bands sensitive to a single workout.
                        stable = []
                        for band in bands:
                            if band.change is None:
                                continue
                            checks = [
                                next(
                                    (
                                        b.change
                                        for b in rules.summaries(a, b, "hr", width)
                                        if b.first == band.first
                                    ),
                                    None,
                                )
                                for a, b in [(old[:i] + old[i + 1 :], new) for i in range(len(old))]
                                + [(old, new[:i] + new[i + 1 :]) for i in range(len(new))]
                            ]
                            stable.append(
                                (
                                    band.first,
                                    round(band.change, 1),
                                    all(x is not None and x * band.change > 0 for x in checks),
                                )
                            )
                        if old or new:
                            print(
                                "bands",
                                window,
                                days,
                                env,
                                terrain,
                                width,
                                len(old),
                                len(new),
                                stable,
                                "curve",
                                bool(curves),
                                flush=True,
                            )
        rows = list(efficiency.long_points(db, cat, date.min, through))
        print(
            "long runs",
            len(rows),
            "drift",
            sum(row.drift.percent is not None for row in rows),
            "exclusions",
            dict(Counter(row.drift.reason for row in rows if row.drift.reason)),
            "close_pairs",
            sum(efficiency.comparable(a, b) for i, a in enumerate(rows) for b in rows[i + 1 :]),
            flush=True,
        )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    run(parser.parse_args().through)
