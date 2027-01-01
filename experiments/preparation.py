"""Read-only pace-band sensitivity on a private restored store."""

from contextlib import closing
from datetime import date, timedelta
from time import perf_counter

from metron.analytics import preparation
from metron.api.sessions import catalogue
from metron.performance import preparation as model
from metron.persistence import performance, zones
from metron.persistence.database import Database


def run() -> None:
    today = date(2026, 12, 31)
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        cat = catalogue(db, owner)
        results = performance.through(db, today)
        versions = zones.history(db)
        race = next(
            r for r in results if r.distance_mm / 1000 == model.MARATHON and model.eligible(r)
        )
        first = race.event_day - model.BUILD
        started = perf_counter()
        archive = list(preparation.collect(db, cat, date.min, today, results))
        print(
            "recordings",
            len(cat.recordings),
            "sessions",
            len(archive),
            "collect_s",
            round(perf_counter() - started, 2),
            flush=True,
        )
        review = model.race_review(race, results)
        print("race gap", review.difference_s, review.difference_pct, review.reference_age_days)
        for distance in model.reference.LADDER:
            refs = preparation.bands(distance, archive, results, versions, 0.03)
            print(
                distance,
                "historical sessions with a dated range",
                sum(refs[s.day] is not None for s in archive),
            )
        for start in (first, today - model.BUILD + timedelta(days=1)):
            sessions = [s for s in archive if start <= s.day < start + model.BUILD]
            print("window", start, "sessions", len(sessions), flush=True)
            for distance in model.reference.LADDER:
                for width in (0.02, 0.03, 0.05):
                    refs = preparation.bands(distance, sessions, results, versions, width)
                    row = model.summarize(distance, start, sessions, refs, versions)
                    assert abs(sum(w.work.in_range for w in row.weeks) - row.work.in_range) < 0.001
                    assert all((s.late_s or 0) <= s.work.in_range + 0.001 for s in row.sessions)
                    assert all(
                        not s.band or not s.band.result or s.band.result.event_day < s.day
                        for s in row.sessions
                    )
                    substantial = [
                        sum(s.work.in_range >= n * 60 and s.longest_s >= 300 for s in row.sessions)
                        for n in (10, 20, 30)
                    ]
                    if distance == model.MARATHON:
                        print(
                            "marathon sessions with 10 min accumulated",
                            sum(s.work.in_range >= 600 for s in row.sessions),
                            "treadmill work min",
                            round(
                                sum(
                                    s.work.classified_s
                                    for s in row.sessions
                                    if s.environment == "treadmill"
                                )
                                / 60,
                                1,
                            ),
                            flush=True,
                        )
                    print(
                        distance,
                        width,
                        "minutes",
                        *(
                            round(v / 60, 1)
                            for v in (
                                row.work.faster,
                                row.work.in_range,
                                row.work.slower,
                                row.work.eligible_s - row.work.classified_s,
                            )
                        ),
                        "substantial",
                        substantial,
                        flush=True,
                    )
                    if width == 0.03 and distance == model.MARATHON:
                        corrected = [
                            s
                            for s in row.sessions
                            if any(b.source == "Athlete override" for b in s.blocks)
                        ]
                        print(
                            "corrected days",
                            [
                                (s.day.isoformat(), round(s.work.classified_s / 60, 1))
                                for s in corrected
                            ],
                        )
                        print("long runs", sum(s.long_run for s in row.sessions))
                        print(
                            "near-band sessions",
                            [
                                (
                                    s.day.isoformat(),
                                    round(s.work.in_range / 60, 1),
                                    round(s.longest_s / 60, 1),
                                )
                                for s in row.sessions
                                if s.work.in_range >= 600
                            ],
                        )
                        print(
                            "missing-work-min",
                            round(
                                sum(
                                    max(0, s.timer_s - s.work.eligible_s - s.background.eligible_s)
                                    for s in row.sessions
                                    if s.timer_s
                                )
                                / 60,
                                1,
                            ),
                            flush=True,
                        )


if __name__ == "__main__":
    run()
