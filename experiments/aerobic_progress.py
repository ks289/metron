"""Evaluate date-matched aerobic baselines on a private archive restore."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import date
from statistics import median

from metron.analytics import aerobic_progress, efficiency
from metron.api.sessions import catalogue
from metron.domain.efficiency import WINDOW_S, periods
from metron.persistence.database import Database


def run(through: date) -> None:
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        cat = catalogue(db, owner)
        first = periods(through, 84).previous_first
        windows, _ = efficiency.collect(db, cat, through, first, (WINDOW_S,))
        runs = list(efficiency.long_points(db, cat, first, through))
    for days in (28, 56, 84):
        span = periods(through, days)
        for environment, terrain in (
            ("outdoor", "lower_climbing"),
            ("outdoor", "rolling"),
            ("treadmill", "treadmill"),
        ):
            progress = aerobic_progress.calculate(
                [
                    point
                    for point in windows[WINDOW_S]
                    if point.environment == environment
                    and point.terrain == terrain
                    and point.override_revision is None
                ],
                [row for row in runs if row.environment == environment and row.terrain == terrain],
                span,
            )
            print(days, environment, terrain, span.previous_first, progress.baseline_last)
            for name, series in (
                ("efficiency", progress.efficiency),
                ("durability", progress.durability),
            ):
                recent = [p for p in series.samples if p.day >= span.recent_first]
                supported = [p for p in series.rolling if p.change is not None]
                print(
                    name,
                    "band",
                    series.band,
                    "baseline",
                    series.baseline,
                    "runs",
                    series.baseline_count,
                    len(recent),
                    "recent median raw",
                    median(p.value for p in recent) if recent else None,
                    "rolling weeks",
                    len(supported),
                    "latest rolling",
                    series.rolling[-1].change if series.rolling else None,
                )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    run(parser.parse_args().through)
