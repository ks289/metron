"""Independent training-load calculations with explicit time and evidence."""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from math import exp
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from metron.domain import intensity

RPE_METHOD = "rpe-timer-treadmill-v1"
TRIMP_METHOD = "banister-recording-mean-v1"
HR_COVERAGE = 0.90
COEFFICIENTS = {"banister_men": (0.64, 1.92), "banister_women": (0.86, 1.67)}
Coefficients = Literal["banister_men", "banister_women"]
SourceText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PEAK_WINDOWS = (15, 30, 60)


class ProfileFields(BaseModel):
    effective_day: date
    resting_bpm: Annotated[int, Field(strict=True, gt=0, lt=300)]
    maximum_bpm: Annotated[int, Field(strict=True, gt=0, le=300)]
    coefficients: Coefficients
    resting_source: SourceText
    maximum_source: SourceText

    @model_validator(mode="after")
    def ordered(self):
        if self.resting_bpm >= self.maximum_bpm:
            raise ValueError("resting_hr_must_be_below_maximum")
        return self


class Profile(ProfileFields):
    revision: int
    saved_at: datetime
    garmin_reference: bool = False


def effective(profiles: Sequence[Profile], day: date | None) -> Profile | None:
    if day is None:
        return None
    # A fixed reference also covers earlier imports. Dated manual edits take precedence.
    manual = (p for p in profiles if not p.garmin_reference and p.effective_day <= day)
    override = max(manual, key=lambda p: (p.effective_day, p.revision), default=None)
    if override:
        return override
    return max((p for p in profiles if p.garmin_reference), key=lambda p: p.revision, default=None)


class Trimp(BaseModel):
    value: float | None = None
    active_s: float | None
    observed_s: float = 0
    mean_bpm: float | None = None
    out_of_range_s: float = 0
    profile_revision: int | None
    reason: str | None = None


def measure_trimp(
    samples: Sequence[intensity.Sample],
    events: Sequence[intensity.Event],
    timer_s: float | None,
    profile: Profile | None,
) -> Trimp:
    windows, reason = intensity.active_windows(events, timer_s)
    revision = profile.revision if profile else None
    if reason:
        return Trimp(active_s=None, profile_revision=revision, reason=reason)
    active_s = sum(w.seconds for w in windows)
    covered = integral = rejected = 0.0
    for seconds, a, b in intensity.intervals(samples, windows):
        if a.hr is None or b.hr is None or not (intensity.usable(a.hr) and intensity.usable(b.hr)):
            continue
        if profile and not (
            profile.resting_bpm <= min(a.hr, b.hr) and max(a.hr, b.hr) <= profile.maximum_bpm
        ):
            rejected += seconds
            continue
        covered += seconds
        integral += a.hr * seconds
    mean = integral / covered if covered else None
    value = None
    if not profile:
        reason = "missing_hr_profile"
    elif mean is None or not active_s or covered < HR_COVERAGE * active_s:
        reason = "insufficient_hr_coverage"
    else:
        a, b = COEFFICIENTS[profile.coefficients]
        fraction = (mean - profile.resting_bpm) / (profile.maximum_bpm - profile.resting_bpm)
        value = covered / 60 * a * fraction * exp(b * fraction)
        if covered < active_s:
            reason = "covered_time_only"
    return Trimp(
        value=value,
        active_s=active_s,
        observed_s=covered,
        mean_bpm=mean,
        out_of_range_s=rejected,
        profile_revision=revision,
        reason=reason,
    )


class RpeLoad(BaseModel):
    value: float | None
    timer_s: float | None
    rating: float | None
    source: Literal["local", "fit"] | None
    basis: Literal["recording", "treadmill_group"]
    reason: str | None = None


def measure_rpe(
    timer_s: float | None,
    rating: float | None,
    source: Literal["local", "fit"] | None,
    *,
    group: bool = False,
    chronology: bool = True,
) -> RpeLoad:
    reason = None
    value = None
    if not chronology:
        reason = "unverified_group_chronology"
    elif rating is None:
        reason = "missing_rpe"
    elif timer_s is None:
        reason = "missing_timer"
    else:
        value = rating * timer_s / 60
    return RpeLoad(
        value=value,
        timer_s=timer_s,
        rating=rating,
        source=source,
        basis="treadmill_group" if group else "recording",
        reason=reason,
    )


class Total(BaseModel):
    value: float | None
    scored: int
    eligible: int
    covered_s: float
    timer_s: float
    complete: bool


def combine_rpe(values: Sequence[RpeLoad]) -> Total:
    known = [value for value in values if value.value is not None]
    return Total(
        value=sum(v.value for v in known if v.value is not None) if known else None,
        scored=len(known),
        eligible=len(values),
        covered_s=sum(v.timer_s or 0 for v in known),
        timer_s=sum(v.timer_s or 0 for v in values),
        complete=bool(known) and len(known) == len(values),
    )


def combine_trimp(values: Sequence[Trimp], timers: Sequence[float | None]) -> Total:
    known = [value for value in values if value.value is not None]
    return Total(
        value=sum(v.value for v in known if v.value is not None) if known else None,
        scored=len(known),
        eligible=len(values),
        covered_s=sum(v.observed_s for v in values),
        timer_s=sum(t or 0 for t in timers),
        complete=bool(known)
        and len(known) == len(values)
        and all(v.reason is None for v in values),
    )


@dataclass(frozen=True)
class Peak:
    mean_bpm: float
    end_at: datetime


def sustained_peaks(
    samples: Sequence[intensity.Sample], events: Sequence[intensity.Event], timer_s: float | None
) -> dict[int, Peak]:
    """Find each recording's highest sustained mean without bridging missing intervals."""
    windows, reason = intensity.active_windows(events, timer_s)
    if reason:
        return {}
    results: dict[int, Peak] = {}
    buffers: dict[int, deque[tuple[float, float]]] = {width: deque() for width in PEAK_WINDOWS}
    totals = dict.fromkeys(PEAK_WINDOWS, (0.0, 0.0))
    previous_end = None
    for seconds, a, b in intensity.intervals(samples, windows):
        if a.hr is None or b.hr is None or not (intensity.usable(a.hr) and intensity.usable(b.hr)):
            continue
        assert b.at is not None
        contiguous = a.at == previous_end
        previous_end = b.at
        for width, queue in buffers.items():
            if not contiguous:
                queue.clear()
            duration, area = totals[width] if contiguous else (0.0, 0.0)
            duration += seconds
            area += a.hr * seconds
            queue.append((seconds, a.hr))
            while duration - queue[0][0] >= width:
                elapsed, rate = queue.popleft()
                duration -= elapsed
                area -= elapsed * rate
            totals[width] = duration, area
            if duration >= width:
                mean = (area - (duration - width) * queue[0][1]) / width
                if width not in results or mean > results[width].mean_bpm:
                    results[width] = Peak(mean, b.at)
    return results
