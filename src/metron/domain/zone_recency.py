"""Read-only pilot for recency-weighting comparable, dated exercise evidence."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from math import exp2, fsum, isfinite


@dataclass(frozen=True)
class RecencySummary:
    observations: int
    latest: date
    effective_count: float
    older_share: float
    mean: float
    quartiles: tuple[float, float, float]


def summarise(
    observations: Iterable[tuple[date, float]],
    as_of: date,
    *,
    half_life_days: float | None,
    older_than_days: int = 180,
) -> RecencySummary | None:
    """Weight one comparable observation per effort. None is the unweighted control."""
    if half_life_days is not None and (not isfinite(half_life_days) or half_life_days <= 0):
        raise ValueError("Half-life must be positive and finite.")
    if older_than_days < 0:
        raise ValueError("The age comparison must be nonnegative.")
    evidence = [(day, value) for day, value in observations if day <= as_of and isfinite(value)]
    if not evidence:
        return None

    latest = max(day for day, _ in evidence)
    # Anchoring at the newest observation cancels out when normalising.
    # It also keeps very old evidence calculable so its staleness stays visible.
    weighted = [
        (value, day, 1.0 if half_life_days is None else exp2(-(latest - day).days / half_life_days))
        for day, value in evidence
    ]
    total = fsum(weight for _, _, weight in weighted)
    bounds = iter((0.25 * total, 0.5 * total, 0.75 * total))
    target = next(bounds)
    cumulative = 0.0
    quartiles = []
    for value, _, weight in sorted(weighted):
        cumulative += weight
        while cumulative >= target:
            quartiles.append(value)
            target = next(bounds, float("inf"))

    old = fsum(weight for _, day, weight in weighted if (as_of - day).days > older_than_days)
    return RecencySummary(
        observations=len(weighted),
        latest=latest,
        effective_count=total**2 / fsum(weight**2 for _, _, weight in weighted),
        older_share=old / total,
        mean=fsum(value * (weight / total) for value, _, weight in weighted),
        quartiles=(quartiles[0], quartiles[1], quartiles[2]),
    )
