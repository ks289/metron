"""Fixed Riegel reference and signed pace comparisons."""

from dataclasses import dataclass

VERSION = "riegel-fixed-v1"
EXPONENT = 1.06
LADDER = (1500, 3000, 5000, 10000, 21097.5, 42195)


@dataclass(frozen=True)
class Mark:
    distance_m: float
    time_s: float

    @property
    def pace(self) -> float:
        return self.time_s * 1000 / self.distance_m


@dataclass(frozen=True)
class Comparison:
    distance_m: float
    actual_s: float | None
    reference_s: float | None
    target_s: float | None
    actual_pace: float | None
    target_pace: float | None
    deficit: float | None
    actual_gap: float | None
    target_gap: float | None
    gap_difference: float | None


def equivalent(anchor: Mark, distance: float) -> Mark:
    return Mark(distance, anchor.time_s * (distance / anchor.distance_m) ** EXPONENT)


def gap(current: Mark | None, previous: Mark | None) -> float | None:
    return current.pace - previous.pace if current and previous else None


def compare(anchor: Mark | None, target: Mark | None, actuals: dict[float, Mark]):
    previous_actual = previous_target = None
    result = []
    for distance in LADDER:
        actual = actuals.get(distance)
        goal = equivalent(target, distance) if target and distance <= target.distance_m else None
        ref = equivalent(anchor, distance) if anchor else None
        actual_gap = gap(actual, previous_actual)
        target_gap = gap(goal, previous_target)
        result.append(
            Comparison(
                distance,
                actual.time_s if actual else None,
                ref.time_s if ref else None,
                goal.time_s if goal else None,
                actual.pace if actual else None,
                goal.pace if goal else None,
                gap(actual, goal),
                actual_gap,
                target_gap,
                actual_gap - target_gap
                if actual_gap is not None and target_gap is not None
                else None,
            )
        )
        previous_actual, previous_target = actual, goal
    return result
