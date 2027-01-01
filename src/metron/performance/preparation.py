"""Dated pace bands and transparent, duration-weighted training evidence."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from metron.domain.long_runs import WINDOW_S, Piece
from metron.performance import reference, shape
from metron.persistence import zones
from metron.persistence.performance import Result

VERSION = "preparation-v1"
BUILD = timedelta(weeks=12)
MARATHON = reference.LADDER[-1]
SHORTER = (21097.5, 10000, 5000)
Side = Literal["faster", "in_range", "slower"]


class Band(BaseModel):
    low: float
    high: float
    pace: float | None
    source: Literal["race_reference", "approved_band", "goal"]
    result: Result | None = None
    revision: int | None = None
    effective_day: date | None = None


def eligible(result: Result) -> bool:
    return (
        result.kind == "race"
        and result.timing in {"chip", "gun"}
        and result.relevance == "Representative"
        and result.effort == "Maximal"
    )


def shorter(results: Iterable[Result], day: date) -> Result | None:
    candidates = [
        r for r in results if r.event_day < day and r.distance_mm / 1000 in SHORTER and eligible(r)
    ]
    return min(
        candidates,
        key=lambda r: (
            day - r.event_day > BUILD,
            SHORTER.index(r.distance_mm / 1000),
            -r.event_day.toordinal(),
            r.result_id,
        ),
        default=None,
    )


def band_for(
    distance: float,
    day: date,
    results: list[Result],
    versions: list[zones.Version],
    width: float,
    goal: reference.Mark | None,
    *,
    equivalents: bool = False,
) -> Band | None:
    anchor = None
    if goal and (distance == goal.distance_m or equivalents):
        pace = reference.equivalent(goal, distance).pace
        source = "goal"
    else:
        approved = zones.effective(versions, "marathon", day) if distance == MARATHON else None
        if approved and approved.marathon:
            low, high = approved.marathon
            return Band(
                low=low,
                high=high,
                pace=None,
                source="approved_band",
                revision=approved.revision,
                effective_day=approved.effective_day,
            )
        anchor = (
            shorter(results, day)
            if distance == MARATHON
            else shape.nearest(
                [r for r in results if eligible(r)], distance, day - timedelta(days=1)
            )
        )
        if anchor is None:
            return None
        pace = reference.equivalent(anchor.mark(), distance).pace
        source = "race_reference"
    return Band(
        low=pace * (1 - width), high=pace * (1 + width), pace=pace, source=source, result=anchor
    )


def side(pace: float, band: Band) -> Side:
    if pace < band.low:
        return "faster"
    if pace > band.high:
        return "slower"
    return "in_range"


@dataclass(frozen=True)
class Work:
    recording_id: UUID
    first: float
    end: float
    source: str
    role: str
    pieces: tuple[Piece, ...]


class Coverage(BaseModel):
    faster: float = 0
    in_range: float = 0
    slower: float = 0
    observed_s: float = 0
    hr_s: float = 0
    paired_hr_s: float = 0
    eligible_s: float = 0
    faster_m: float = 0
    in_range_m: float = 0
    slower_m: float = 0

    @property
    def classified_s(self) -> float:
        return self.faster + self.in_range + self.slower

    def add(self, other: Coverage) -> None:
        for name in type(self).model_fields:
            setattr(self, name, getattr(self, name) + getattr(other, name))


class BlockView(BaseModel):
    recording_id: UUID
    first: float
    end: float
    source: str
    role: str
    pace: float | None
    hr: float | None
    paired_hr: float | None
    category: Side | None
    coverage: Coverage
    longest_s: float
    late_s: float


def measure(work: Work, band: Band | None, late_start: float | None) -> BlockView:
    coverage = Coverage()
    metres = beats = paired_beats = late_s = continuous = longest = 0.0
    previous = None
    for piece in work.pieces:
        seconds = piece.seconds
        coverage.eligible_s += seconds
        if piece.hr is not None:
            coverage.hr_s += seconds
            beats += seconds * piece.hr
        if not piece.metres:
            previous = None
            continue
        coverage.observed_s += seconds
        if piece.hr is not None:
            coverage.paired_hr_s += seconds
            paired_beats += seconds * piece.hr
        metres += piece.metres
        if band is None:
            continue
        category = side(1000 * seconds / piece.metres, band)
        setattr(coverage, category, getattr(coverage, category) + seconds)
        metres_field = f"{category}_m"
        setattr(coverage, metres_field, getattr(coverage, metres_field) + piece.metres)
        if category != "in_range":
            previous = None
            continue
        continuous = (continuous if piece.first == previous else 0.0) + seconds
        previous = piece.end
        longest = max(longest, continuous)
        if late_start is not None:
            late_s += max(0.0, piece.end - max(piece.first, late_start))
    pace = 1000 * coverage.observed_s / metres if metres else None
    return BlockView(
        recording_id=work.recording_id,
        first=work.first,
        end=work.end,
        source=work.source,
        role=work.role,
        pace=pace,
        hr=beats / coverage.hr_s if coverage.hr_s else None,
        paired_hr=paired_beats / coverage.paired_hr_s if coverage.paired_hr_s else None,
        category=side(pace, band) if pace and band else None,
        coverage=coverage,
        longest_s=longest,
        late_s=late_s,
    )


def late_boundary(blocks: list[Work]) -> tuple[UUID, float] | None:
    if not blocks:
        return None
    last = blocks[-1]
    return last.recording_id, last.end - WINDOW_S


@dataclass(frozen=True)
class Session:
    id: UUID
    day: date
    title: str
    purpose: str | None
    environment: str
    timer: float | None
    distance_m: float | None
    rpe: float | None
    long_run: bool
    blocks: list[Work]


class SessionView(BaseModel):
    id: UUID
    day: date
    title: str
    purpose: str | None
    environment: str
    timer_s: float | None
    distance_m: float | None
    rpe: float | None
    band: Band | None
    long_run: bool
    blocks: list[BlockView]
    work: Coverage
    background: Coverage
    longest_s: float
    late_s: float | None
    substantial: bool
    late_pace_change: float | None = None
    late_hr_change: float | None = None
    lt1: float | None = None
    lt2: float | None = None
    threshold_revision: int | None = None


class Week(BaseModel):
    first: date
    work: Coverage
    long_run_s: float
    sessions: int


class DistanceView(BaseModel):
    distance_m: float
    work: Coverage
    background: Coverage
    weeks: list[Week]
    previous_work: Coverage | None
    sessions: list[SessionView]


class RaceReview(BaseModel):
    race: Result
    anchor: Result | None
    equivalent_s: float | None
    difference_s: float | None
    difference_pct: float | None
    reference_age_days: int | None
    alternatives: list[tuple[Result, str]]


class Report(BaseModel):
    version: str = VERSION
    first: date
    through: date
    distance: DistanceView
    rows: list[DistanceView]
    races: list[Result]
    conversion: RaceReview | None


def race_review(race: Result, results: list[Result]) -> RaceReview:
    anchor = shorter(results, race.event_day)
    equivalent = reference.equivalent(anchor.mark(), MARATHON).time_s if anchor else None
    gap = race.finish_ms / 1000 - equivalent if equivalent and eligible(race) else None
    alternatives = [
        (
            r,
            "Outside the build or lower reference priority"
            if eligible(r)
            else "Requires a representative, maximal chip or gun result",
        )
        for r in results
        if r.event_day < race.event_day and r.distance_mm / 1000 in SHORTER and r != anchor
    ]
    return RaceReview(
        race=race,
        anchor=anchor,
        equivalent_s=equivalent,
        difference_s=gap,
        difference_pct=100 * gap / equivalent if gap is not None and equivalent else None,
        reference_age_days=(race.event_day - anchor.event_day).days if anchor else None,
        alternatives=alternatives,
    )


MAIN = {"work", "main"}


def compare_blocks(s: Session, blocks: list[BlockView]) -> tuple[float | None, float | None]:
    reps = [b for b in blocks if b.role == "work" and b.pace and b.coverage.observed_s >= 300]
    if not s.long_run or s.purpose in {"Progression", "Fast finish"} or len(reps) < 2:
        return None, None
    first, last = reps[0], reps[-1]
    if (
        abs(first.coverage.observed_s - last.coverage.observed_s) > 0.2 * first.coverage.observed_s
        or first.source != last.source
        or first.recording_id != last.recording_id
        or first.pace is None
        or last.pace is None
    ):
        return None, None
    return (
        last.pace - first.pace,
        last.paired_hr - first.paired_hr
        if last.paired_hr is not None
        and first.paired_hr is not None
        and all(b.coverage.paired_hr_s >= 0.8 * b.coverage.eligible_s for b in (first, last))
        else None,
    )


def session_view(
    session: Session,
    band: Band | None,
    threshold: zones.Version | None,
    minimum: int,
) -> SessionView:
    main = [work for work in session.blocks if work.role in MAIN]
    late = late_boundary(main) if session.long_run else None
    blocks = [
        measure(
            work,
            band,
            late[1] if late and work.recording_id == late[0] and work.role in MAIN else None,
        )
        for work in session.blocks
    ]
    work, background = Coverage(), Coverage()
    work_blocks = [b for b in blocks if b.role in MAIN]
    for block in blocks:
        (work if block.role in MAIN else background).add(block.coverage)
    longest = max((b.longest_s for b in work_blocks), default=0.0)
    pace_change, hr_change = compare_blocks(session, blocks)
    return SessionView(
        id=session.id,
        day=session.day,
        title=session.title,
        purpose=session.purpose,
        environment=session.environment,
        timer_s=session.timer,
        distance_m=session.distance_m,
        rpe=session.rpe,
        band=band,
        long_run=session.long_run,
        blocks=blocks,
        work=work,
        background=background,
        longest_s=longest,
        late_s=sum(b.late_s for b in work_blocks) if late and work.classified_s else None,
        substantial=work.in_range >= minimum and longest >= 300,
        late_pace_change=pace_change,
        late_hr_change=hr_change,
        lt1=threshold.lt1 if threshold else None,
        lt2=threshold.lt2 if threshold else None,
        threshold_revision=threshold.revision if threshold else None,
    )


def summarize(
    distance: float,
    first: date,
    sessions: list[Session],
    bands: dict[date, Band | None],
    versions: list[zones.Version],
    *,
    minimum: int = 1200,
    compare_previous: bool = False,
) -> DistanceView:
    work, background, previous = Coverage(), Coverage(), Coverage()
    weeks = [
        Week(first=first + timedelta(weeks=n), work=Coverage(), long_run_s=0, sessions=0)
        for n in range(12)
    ]
    selected = []
    for session in sessions:
        index = (session.day - first).days // 7
        if index >= 12 or (index < 0 and not compare_previous) or index < -12:
            continue
        view = session_view(
            session, bands[session.day], zones.effective(versions, "pace", session.day), minimum
        )
        if index < 0:
            previous.add(view.work)
            continue
        week = weeks[index]
        week.work.add(view.work)
        week.sessions += int(view.substantial)
        if view.long_run:
            week.long_run_s += view.work.in_range
        work.add(view.work)
        background.add(view.background)
        selected.append(view)
    return DistanceView(
        distance_m=distance,
        work=work,
        background=background,
        weeks=weeks,
        previous_work=previous if compare_previous else None,
        sessions=selected,
    )
