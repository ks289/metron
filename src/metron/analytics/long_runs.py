"""Project logical endurance sessions and measure their observed main work."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from itertools import batched
from statistics import median
from uuid import UUID

from pydantic import BaseModel

from metron.analytics.workout_comparison import environment
from metron.api.intensity import streams
from metron.api.sessions import Catalogue, stale
from metron.domain import intensity, sessions
from metron.domain import long_runs as rules
from metron.domain.classification import Block
from metron.persistence import explorer, zones
from metron.persistence import sessions as saved_sessions
from metron.persistence.schema import Connection

SIDES = {"warmup", "cooldown"}
RACES = {"Race", "Time trial"}
REVIEW = "metron.metron.training_insight_review"


class Review(BaseModel):
    revision: int
    note: str | None
    choice: str


@dataclass(frozen=True)
class Main:
    recording: explorer.Recording
    trim: tuple[Block, ...]
    selected: tuple[Block, ...]
    distance: float | None
    timer: float | None
    ranges_stale: bool = False


@dataclass(frozen=True)
class Scope:
    id: UUID
    day: date
    members: tuple[explorer.Recording, ...]
    main: tuple[Main, ...]
    purpose: str | None
    environment: str
    race: bool


class Trace(BaseModel):
    recording_id: UUID
    first: float
    end: float
    kind: str
    seconds: float | None = None
    distance_m: float | None = None
    pace_s_km: float | None = None


class Overview(BaseModel):
    id: UUID
    day: date
    title: str
    purpose: str | None
    environment: str
    race: bool
    main_distance_m: float | None
    main_timer_s: float | None
    whole_distance_m: float | None
    whole_timer_s: float | None
    reasons: tuple[str, ...]
    review: Review | None
    tags: list[str] = []
    pace_covered_s: float = 0
    hr_covered_s: float = 0
    rpe_load: float | None = None
    rpe_complete: bool = False
    trimp: float | None = None
    trimp_complete: bool = False
    quality_s: float | None = None
    quality_m: float | None = None
    marathon_s: float | None = None
    late_marathon_s: float | None = None


class Detail(BaseModel):
    item: Overview
    blocks: list[Trace]
    drift: rules.Drift
    drift_recording: UUID | None = None
    late: rules.Window | None = None
    late_recording: UUID | None = None
    pace_revision: int | None = None
    hr_revision: int | None = None
    marathon_revision: int | None = None
    marathon_band: tuple[float, float] | None = None


def review_choices(db: Connection) -> dict[UUID, Review]:
    return {
        UUID(key.split(":")[1]): Review(revision=revision, choice=choice, note=note)
        for key, revision, choice, note in db.execute(f"""
            SELECT review_key,revision,choice,note FROM {REVIEW}
            WHERE review_key LIKE 'long-run:%'
            QUALIFY row_number() OVER(PARTITION BY review_key ORDER BY revision DESC)=1
        """).fetchall()
    }


def scope(db: Connection, cat: Catalogue, anchor: UUID) -> Scope | None:
    row = cat.recordings[anchor]
    state = cat.states.get(anchor)
    members = (
        state.members
        if state and state.members
        else (sessions.Member(activity_id=anchor, role="main"),)
    )
    rows = tuple(
        sorted(
            (cat.recordings[m.activity_id] for m in members), key=lambda r: r.summary.start_at_utc
        )
    )
    if rows[0].local_date is None:
        return None
    mains = []
    chronology = sessions.proves_chronology([cat.facts[r.id] for r in rows])
    for member in members:
        if member.role in SIDES:
            continue
        recording = cat.recordings[member.activity_id]
        manual = tuple(s for s in member.segments if not stale(s, recording))
        ranges_stale = len(manual) != len(member.segments)
        selected = tuple(
            Block(start_s=s.start_s, end_s=s.end_s, role=s.role, lap=s.lap)
            for s in manual
            if s.role in sessions.MAIN_ROLES
        )
        source = recording.analysis.structure.blocks if recording.analysis else ()
        trim = tuple(b for b in source if b.role in SIDES and b.lap is not None)
        if member.role not in sessions.MAIN_ROLES and not selected:
            continue
        summary = recording.summary
        distance, timer = summary.distance_m, summary.timer_duration_s
        # Trim attributable FIT laps from the canonical total. A manual main
        # range uses its own measured scope. A stale manual range stays unknown.
        if ranges_stale:
            distance = timer = None
        elif selected:
            samples, events = streams(db, [recording.processing])
            measured = sessions.Measurements(
                cat.facts[recording.id],
                samples.get(recording.processing, []),
                events.get(recording.processing, []),
            )
            laps = {lap.seq: lap for lap in saved_sessions.laps(db, recording)}
            parts = [
                measured.measure(s, laps.get(s.lap))
                for s in manual
                if s.role in sessions.MAIN_ROLES
            ]
            combined = sessions.combine(parts)
            distance = combined.distance_m if combined.distance_complete else None
            timer = combined.timer_s if combined.timer_complete else None
            trim = ()
        elif trim:
            laps = {lap.seq: lap for lap in saved_sessions.laps(db, recording)}
            cut = [laps[b.lap] for b in trim if b.lap in laps]
            cut_d, cut_t = (
                rules.total([lap.distance_m for lap in cut]),
                rules.total([lap.timer_s for lap in cut]),
            )
            distance = (
                distance - cut_d
                if distance is not None and cut_d is not None and distance >= cut_d
                else None
            )
            timer = (
                timer - cut_t
                if timer is not None and cut_t is not None and timer >= cut_t
                else None
            )
        mains.append(
            Main(
                recording,
                trim,
                selected,
                distance if chronology else None,
                timer if chronology else None,
                ranges_stale or not chronology,
            )
        )
    if not mains or (row.purpose.effective in {"Warm-up", "Cool-down"} and len(rows) == 1):
        return None
    mains.sort(key=lambda main: main.recording.summary.start_at_utc)
    primary = mains[0].recording
    setting = environment(primary)
    if setting == "unknown":
        setting = primary.listing_environment or setting
    return Scope(
        anchor,
        rows[0].local_date,
        rows,
        tuple(mains),
        primary.purpose.effective,
        setting if len(mains) == 1 else "mixed",
        any(r.purpose.effective in RACES for r in rows),
    )


def catalogue(db: Connection, cat: Catalogue, as_of: date) -> dict[UUID, tuple[Scope, Overview]]:
    choices = review_choices(db)
    available = [
        value
        for uid in cat.facts
        if cat.owner_ids.get(uid, uid) == uid
        and (value := scope(db, cat, uid))
        and value.day <= as_of
    ]
    recent: list[tuple[date, float, float]] = []
    result = {}
    for value in sorted(available, key=lambda s: (s.day, s.members[0].summary.start_at_utc)):
        uid, day = value.id, value.day
        distance = rules.total([m.distance for m in value.main])
        timer = rules.total([m.timer for m in value.main])
        baseline = [(d, t) for on, d, t in recent if 0 < (day - on).days <= 84]
        typical_d = median(d for d, _ in baseline) if len(baseline) >= 8 else None
        typical_t = median(t for _, t in baseline) if len(baseline) >= 8 else None
        if distance and timer and not value.race:
            recent.append((day, distance, timer))
        review = choices.get(uid)
        reasons = rules.eligibility(
            distance, timer, typical_d, typical_t, value.purpose, review.choice if review else None
        )
        result[uid] = (
            value,
            Overview(
                id=uid,
                day=day,
                title=value.main[0].recording.title,
                purpose=value.purpose,
                environment=value.environment,
                race=value.race,
                main_distance_m=distance,
                main_timer_s=timer,
                whole_distance_m=rules.total([r.summary.distance_m for r in value.members]),
                whole_timer_s=rules.total([r.summary.timer_duration_s for r in value.members]),
                reasons=reasons,
                review=review,
            ),
        )
    return result


def recorded(main: Main, samples, events):
    start = main.recording.summary.start_at_utc
    windows, _ = intensity.active_windows(events, main.recording.summary.timer_duration_s)
    clock = [((w.start - start).total_seconds(), (w.end - start).total_seconds()) for w in windows]
    chunks: list[list[rules.Piece]] = []
    previous = None
    timer_index = -1
    for seconds, a, b in intensity.intervals(samples, windows):
        assert a.at is not None and b.at is not None
        first, end = (a.at - start).total_seconds(), (b.at - start).total_seconds()
        # Even a short pause is a hard boundary. Gaps up to five seconds may
        # remain in a window's elapsed span and never earn measured coverage.
        before = timer_index
        while timer_index + 1 < len(clock) and clock[timer_index + 1][0] <= first:
            timer_index += 1
        if not chunks or before != timer_index or previous is None or first - previous > 5:
            chunks.append([])
        previous = end
        if main.selected and not any(s.start_s <= first and end <= s.end_s for s in main.selected):
            previous = None
            continue
        if any(s.start_s < end and s.end_s > first for s in main.trim):
            previous = None
            continue
        d = (
            b.distance_m - a.distance_m
            if a.distance_m is not None and b.distance_m is not None
            else None
        )
        grade = (
            b.altitude - a.altitude if a.altitude is not None and b.altitude is not None else None
        )
        chunks[-1].append(
            rules.Piece(
                first,
                end,
                d if d is not None and 0 <= d <= 12 * seconds else None,
                (a.hr + b.hr) / 2
                if a.hr is not None and b.hr is not None and 0 < a.hr <= 240 and 0 < b.hr <= 240
                else None,
                max(grade, 0) if grade is not None else None,
                max(-grade, 0) if grade is not None else None,
            )
        )
    warm = rules.WARMUP_S
    floor = rules.WARMUP_S
    for first, end in clock:
        if end - first >= warm:
            floor = first + warm
            break
        warm -= end - first
    return [chunk for chunk in chunks if chunk], floor


def trace(main: Main) -> list[Trace]:
    row = main.recording
    blocks = main.selected or (row.analysis.structure.blocks if row.analysis else ())
    return [Trace(recording_id=row.id, first=b.start_s, end=b.end_s, kind=b.role) for b in blocks]


def analyse(item: Overview, scope: Scope, samples, events, versions: list[zones.Version]) -> Detail:
    pace_zone = zones.effective(versions, "pace", scope.day)
    hr_zone = zones.effective(versions, "hr", scope.day)
    marathon = zones.effective(versions, "marathon", scope.day)
    tags: set[str] = set()
    blocks = []
    pace_s = hr_s = quality_s = quality_m = mp_s = late_mp_s = threshold_s = low_s = steady_s = 0.0
    candidates = []
    late, late_id = None, None
    for main in scope.main:
        row = main.recording
        late, late_id = None, None
        if main.ranges_stale:
            continue
        blocks.extend(trace(main))
        chunks, floor = recorded(
            main, samples.get(row.processing, []), events.get(row.processing, [])
        )
        if not chunks:
            continue
        pattern = row.analysis.structure if row.analysis else None
        last = chunks[-1][-1].end
        last_chunk = chunks[-1]
        late = rules.measure(last_chunk, max(last_chunk[0].first, last - rules.WINDOW_S), last)
        late_id = row.id
        faster = False
        if last - last_chunk[0].first >= 1800:
            early_finish = rules.measure(last_chunk, last - 1800, last - 900)
            finish = rules.measure(last_chunk, last - 900, last)
            faster = bool(
                finish.moving_pace_s_km
                and early_finish.moving_pace_s_km
                and finish.moving_pace_s_km <= 0.92 * early_finish.moving_pace_s_km
            )
            if faster:
                tags.add("Fast finish")
                blocks.append(
                    Trace(
                        recording_id=row.id,
                        first=last - 900,
                        end=last,
                        kind="fast_finish",
                        pace_s_km=finish.moving_pace_s_km,
                    )
                )
        if pattern and pattern.shape == "progression" or row.purpose.effective == "Progression":
            tags.add("Progressive")
        bounds = [(floor, last - 900 if faster else last)]
        if main.selected:
            bounds = [
                (max(floor, b.start_s), min(last - 900 if faster else last, b.end_s))
                for b in main.selected
            ]
        if (
            scope.race
            or tags.intersection({"Progressive"})
            or row.purpose.effective in {"Intervals", "Tempo"}
            or pattern
            and pattern.shape in {"repeats", "strides"}
        ):
            drift = rules.Drift(reason="structured_or_race_effort")
        else:
            drift = rules.choose_windows(chunks, bounds, treadmill=scope.environment == "treadmill")
        candidates.append((drift, row.id))
        for chunk in chunks:
            for p in chunk:
                seconds = p.seconds
                hr_s += seconds if p.hr is not None else 0
                if not p.metres:
                    continue
                pace_s += seconds
                pace = 1000 * seconds / p.metres
                mp = bool(
                    marathon
                    and marathon.marathon
                    and marathon.marathon[0] <= pace <= marathon.marathon[1]
                )
                lt2 = bool(pace_zone and pace_zone.lt2 and pace <= pace_zone.lt2)
                if mp or lt2:
                    quality_s += seconds
                    quality_m += p.metres
                if mp:
                    mp_s += seconds
                    if main is scope.main[-1]:
                        late_mp_s += max(0, p.end - max(p.first, last - rules.WINDOW_S))
                if lt2:
                    threshold_s += seconds
                if pace_zone and pace_zone.lt1:
                    if pace > pace_zone.lt1:
                        low_s += seconds
                    elif pace_zone.lt2 and pace > pace_zone.lt2:
                        steady_s += seconds
        if row.purpose.effective in {"Easy", "Easy long run", "Recovery"}:
            tags.add("Easy aerobic")
    if pace_s and low_s >= max(900, pace_s * 0.4):
        tags.add("Easy aerobic")
    if steady_s >= 600 or scope.purpose == "Steady":
        tags.add("Steady/LT1")
    if mp_s >= 600:
        tags.add("Marathon pace")
    if threshold_s >= 480:
        tags.add("Threshold")
    if (low_s >= 600 and quality_s >= 600) or scope.purpose == "Intervals":
        tags.add("Mixed intensity")
    drift, drift_id = max(
        candidates,
        key=lambda pair: (pair[0].percent is not None, pair[0].early is not None),
        default=(rules.Drift(reason="timer_or_stream_unavailable"), None),
    )
    summary = item.model_copy(
        update={
            "tags": sorted(tags),
            "pace_covered_s": pace_s,
            "hr_covered_s": hr_s,
            "quality_s": quality_s if pace_s and (pace_zone or marathon) else None,
            "quality_m": quality_m if pace_s and (pace_zone or marathon) else None,
            "marathon_s": mp_s if pace_s and marathon else None,
            "late_marathon_s": late_mp_s
            if late is not None and late.moving_pace_s_km and marathon
            else None,
        }
    )
    return Detail(
        item=summary,
        blocks=blocks,
        drift=drift,
        drift_recording=drift_id,
        late=late,
        late_recording=late_id,
        pace_revision=pace_zone.revision if pace_zone else None,
        hr_revision=hr_zone.revision if hr_zone else None,
        marathon_revision=marathon.revision if marathon else None,
        marathon_band=marathon.marathon if marathon else None,
    )


def analyses(db: Connection, selected: Sequence[tuple[Scope, Overview]]):
    versions = zones.history(db)
    for batch in batched(selected, 12, strict=False):
        samples, events = streams(
            db, [m.recording.processing for scope, _ in batch for m in scope.main]
        )
        for scope, item in batch:
            yield analyse(item, scope, samples, events, versions)
