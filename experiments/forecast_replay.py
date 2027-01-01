"""M-020 Gate A. Compare predeclared forecasts with independently timed outcomes."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import exp, log
from statistics import median
from zoneinfo import ZoneInfo

from metron.api.sessions import catalogue
from metron.performance import ladder, reference, shape
from metron.performance.preparation import eligible
from metron.persistence import performance
from metron.persistence.database import Database


@dataclass(frozen=True)
class Prediction:
    model: str
    time_s: float
    anchors: tuple[performance.Result, ...]


def reviewed(result: performance.Result) -> bool:
    return (
        result.distance_mm / 1000 in reference.LADDER
        and result.relevance == "Representative"
        and result.effort == "Maximal"
        and (
            eligible(result)
            or result.kind == "trial"
            and result.timing in {"self_timed", "chip", "gun"}
        )
    )


def pools(results, target, cutoff, owner_ids):
    grouped = owner_ids.get(target.activity_id, target.activity_id) if target.activity_id else None
    return [
        r
        for r in results
        if r.event_day <= cutoff
        and r.result_id != target.result_id
        and (
            grouped is None
            or r.activity_id is None
            or owner_ids.get(r.activity_id, r.activity_id) != grouped
        )
        and (r.kind == "trial") == (target.kind == "trial")
    ]


def weight(on: date, through: date) -> float:
    return 2 ** (-(through - on).days / 120)


def within_period_slope(prior, through):
    """Remove period intercepts before fitting the distance exponent."""
    periods = defaultdict(list)
    for r in prior:
        periods[(through - r.event_day).days // 84].append(r)
    numerator = denominator = 0.0
    supported = []
    for rows in periods.values():
        if len({r.distance_mm for r in rows}) < 2:
            continue
        points = [
            (log(r.mark().distance_m), log(r.mark().time_s), weight(r.event_day, through))
            for r in rows
        ]
        total = sum(w for _, _, w in points)
        xbar = sum(x * w for x, _, w in points) / total
        ybar = sum(y * w for _, y, w in points) / total
        numerator += sum(w * (x - xbar) * (y - ybar) for x, y, w in points)
        denominator += sum(w * (x - xbar) ** 2 for x, _, w in points)
        supported.extend(rows)
    if not denominator:
        return None
    # Three effective observed pairs blend equally with the default exponent.
    n = len(supported) - len({(through - r.event_day).days // 84 for r in supported})
    slope = (n * numerator / denominator + 3 * reference.EXPONENT) / (n + 3)
    return min(1.20, max(1.0, slope)), tuple(supported)


def weighted_time(prior, distance, end, exponent):
    weights = [weight(r.event_day, end) for r in prior]
    level = sum(
        w * (log(r.mark().time_s) - exponent * log(r.mark().distance_m))
        for r, w in zip(prior, weights, strict=True)
    ) / sum(weights)
    return exp(level + exponent * log(distance))


def forecasts(prior, distance, end):
    prior = [r for r in prior if reviewed(r)]
    estimates = []
    exact = [r for r in prior if r.mark().distance_m == distance]
    if exact:
        r = max(exact, key=lambda r: (r.event_day, -r.finish_ms, r.result_id))
        estimates.append(Prediction("last_exact", r.mark().time_s, (r,)))
    fixed = shape.nearest(prior, distance, end)
    if fixed:
        estimates.append(
            Prediction(
                "fixed_riegel", reference.equivalent(fixed.mark(), distance).time_s, (fixed,)
            )
        )
    # Multiple-anchor and personal fits use non-marathon results in the last year.
    if distance == 42195:
        return estimates
    recent = [r for r in prior if r.distance_mm < 42195000 and (end - r.event_day).days <= 365]
    if len(recent) >= 2:
        estimates.append(
            Prediction(
                "weighted_fixed",
                weighted_time(recent, distance, end, reference.EXPONENT),
                tuple(recent),
            )
        )
        if fit := within_period_slope(recent, end):
            exponent, sources = fit
            if (
                min(r.mark().distance_m for r in sources)
                <= distance
                <= max(r.mark().distance_m for r in sources)
            ):
                estimates.append(
                    Prediction(
                        "personal", weighted_time(recent, distance, end, exponent), tuple(recent)
                    )
                )
    return estimates


def boundary(cutoff, timezone):
    return datetime.combine(cutoff, time.max, timezone).astimezone(UTC)


def clusters(results, within=7):
    previous = None
    group = 0
    for result in sorted(results, key=lambda r: r.event_day):
        if previous is None or (result.event_day - previous).days > within:
            group += 1
        previous = result.event_day
        yield result.result_id, group


def score(prediction, target):
    actual = target.mark().time_s
    error = prediction.time_s - actual
    return (error, 100 * error / actual)


def run(through, timezone):
    with closing(Database.start(read_only=True)) as owner, owner.read() as db:
        cat = catalogue(db, owner)
        results = performance.through(db, through)
        discovered = ladder.discover(cat.recordings.values(), results, performance.hidden(db))
        outcomes = [r for r in results if reviewed(r)]
        cluster = dict(clusters(outcomes))
        print(
            "recordings",
            len(cat.recordings),
            "saved_results",
            len(results),
            "outcomes",
            len(outcomes),
            "event_clusters",
            len(set(cluster.values())),
        )
        print(
            "unlinked_candidates",
            dict(Counter((r.kind, r.dismissed, bool(r.matches)) for r in discovered)),
        )
        for r in results:
            print(
                "review",
                r.event_day,
                r.distance_mm / 1000,
                r.finish_ms,
                r.effort,
                r.relevance,
                r.timing,
                "scored" if reviewed(r) else "context only",
            )
        for mode in ("strict", "retrospective"):
            for lead in (7, 28):
                errors = defaultdict(list)
                for event in outcomes:
                    cutoff = event.event_day - timedelta(days=lead)
                    known = boundary(cutoff, timezone)
                    visible = (
                        performance.through(db, cutoff, known) if mode == "strict" else results
                    )
                    prior = pools(visible, event, cutoff, cat.owner_ids)
                    values = forecasts(prior, event.mark().distance_m, cutoff)
                    print(
                        mode,
                        lead,
                        event.event_day,
                        cutoff,
                        known.isoformat(),
                        "prior",
                        len(prior),
                        "predictions",
                        [
                            (
                                p.model,
                                round(p.time_s, 2),
                                round(score(p, event)[0], 2),
                                [r.event_day.isoformat() for r in p.anchors],
                            )
                            for p in values
                        ],
                    )
                    for p in values:
                        errors[p.model].append(
                            (*score(p, event), p.anchors[0].event_day, cluster[event.result_id])
                        )
                    if mode == "retrospective":
                        for r in prior:
                            if r.effort != "Hard" or r.timing not in {"chip", "gun"}:
                                continue
                            estimate = reference.equivalent(
                                r.mark(), event.mark().distance_m
                            ).time_s
                            print(
                                "hard sensitivity",
                                lead,
                                r.event_day,
                                event.event_day,
                                round(estimate, 2),
                                round(estimate - event.mark().time_s, 2),
                            )
                for model in ("last_exact", "fixed_riegel", "weighted_fixed", "personal"):
                    data = errors[model]
                    print(
                        "summary",
                        mode,
                        lead,
                        model,
                        "coverage",
                        f"{len(data)}/{len(outcomes)}",
                        "clusters",
                        len({group for _, _, _, group in data}),
                        "median_abs_s",
                        median(abs(sec) for sec, _, _, _ in data) if data else None,
                        "median_abs_pct",
                        median(abs(pct) for _, pct, _, _ in data) if data else None,
                        "mean_signed_s",
                        sum(sec for sec, _, _, _ in data) / len(data) if data else None,
                    )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--timezone", default="Europe/London")
    options = parser.parse_args()
    run(options.through, ZoneInfo(options.timezone))
