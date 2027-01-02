"""Project selected Garmin recordings into shared paired-window observations."""

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, timedelta
from itertools import batched
from uuid import UUID

from pydantic import BaseModel

from metron.analytics import long_runs, workout_comparison
from metron.api.intensity import streams
from metron.api.load import rating_sources
from metron.api.sessions import Catalogue
from metron.domain import efficiency as rules
from metron.domain import long_runs as paired
from metron.domain import sessions
from metron.persistence import annotations, indoor, performance
from metron.persistence import sessions as saved_sessions
from metron.persistence.schema import Connection

QUALITY = {"Intervals", "Tempo", "Threshold", "Progression", "Race", "Time trial", "Strides"}


class LongPoint(BaseModel):
    id: UUID
    recording_id: UUID | None
    day: date
    title: str
    main_s: float | None
    late_elapsed_s: float | None
    environment: str
    tags: list[str]
    drift: paired.Drift
    terrain: rules.Terrain
    preceding_distance_m: float | None = None
    distance_m: float | None = None
    avg_hr_bpm: int | None = None


class Segment(BaseModel):
    first: float
    end: float
    pace: float | None
    hr: float | None


class Trace(BaseModel):
    recording_id: UUID
    selection: int
    windows: list[Segment]
    gaps: list[tuple[float, float]]
    phases: list[long_runs.Trace]
    rpe: int | None
    garmin_note: str | None
    note: str | None


def environment(row) -> str:
    setting = workout_comparison.environment(row)
    if setting == "unknown":
        setting = row.listing_environment or "unknown"
    if setting in {"street", "outdoor", "trail"}:
        return "outdoor"
    return "treadmill" if setting == "treadmill" else "other"


def allowed(main: long_runs.Main, floor: float, end: float) -> list[tuple[float, float]]:
    row = main.recording
    if main.ranges_stale:
        return []
    structure = row.analysis.structure if row.analysis else None
    if row.purpose.effective in {"Race", "Time trial", "Progression", "Fast finish"}:
        return []
    if not main.selected and structure and structure.shape in {"progression", "repeats", "strides"}:
        return []
    if row.purpose.effective in QUALITY and not main.selected:
        return []
    if main.selected:
        return [(max(floor, b.start_s), b.end_s) for b in main.selected if b.end_s > floor]
    if structure and structure.blocks:
        main_blocks = [
            (max(floor, b.start_s), b.end_s)
            for b in structure.blocks
            if b.role in sessions.MAIN_ROLES and b.end_s > floor
        ]
        if main_blocks or any(b.role != "other" for b in structure.blocks):
            return main_blocks
    return [(floor, end)]


def lap_overrides(db: Connection, main: long_runs.Main):
    row = main.recording
    edit = indoor.current(db, row) if indoor.is_treadmill(row) else None
    if not edit or not edit.paces or not indoor.matches(edit, row):
        return [], None
    return [
        (lap.start_s, lap.end_s, edit.paces[lap.seq])
        for lap in saved_sessions.laps(db, row)
        if lap.seq in edit.paces
    ], edit.revision


def event_sessions(db: Connection, cat: Catalogue, through: date) -> set[UUID]:
    return {
        cat.owner_ids.get(result.activity_id, result.activity_id)
        for result in performance.through(db, through)
        if result.activity_id
    }


def collect(
    db: Connection,
    cat: Catalogue,
    through: date,
    first: date,
    sizes: Sequence[int],
) -> tuple[dict[int, list[rules.Point]], dict[int, Counter[tuple[str, str]]]]:
    blocked = event_sessions(db, cat, through)
    scopes = [
        scope for scope, _ in long_runs.catalogue(db, cat, through).values() if first <= scope.day
    ]
    points: dict[int, list[rules.Point]] = {size: [] for size in sizes}
    counts: dict[int, Counter[tuple[str, str]]] = {size: Counter() for size in sizes}
    for batch in batched(scopes, 12, strict=False):
        samples, events = streams(
            db, [m.recording.processing for scope in batch for m in scope.main]
        )
        for scope in batch:
            mains = []
            exclusions = set()
            setting = environment(scope.main[0].recording)
            if not scope.race and scope.id not in blocked:
                for main in scope.main:
                    row = main.recording
                    if main.ranges_stale:
                        exclusions.add("stale_ranges")
                        continue
                    chunks, floor = long_runs.recorded(
                        main, samples.get(row.processing, []), events.get(row.processing, [])
                    )
                    if not chunks:
                        exclusions.add("timer_or_stream_unavailable")
                        continue
                    if ranges := allowed(main, floor, chunks[-1][-1].end):
                        edits, revision = lap_overrides(db, main)
                        mains.append(
                            (
                                row,
                                [rules.corrected(chunk, edits) for chunk in chunks]
                                if edits
                                else chunks,
                                ranges,
                                edits,
                                revision,
                            )
                        )
            for size in sizes:
                reason = (
                    "short_steady_span"
                    if mains
                    else "stale_ranges"
                    if "stale_ranges" in exclusions
                    else "timer_or_stream_unavailable"
                    if "timer_or_stream_unavailable" in exclusions
                    else "race_or_structured"
                )
                for row, chunks, ranges, edits, revision in mains:
                    window, reason = rules.first_steady(chunks, ranges, size)
                    if window is None:
                        continue
                    env = environment(row)
                    points[size].append(
                        rules.Point(
                            id=row.id,
                            session_id=scope.id,
                            day=scope.day,
                            title=row.title,
                            environment=env,
                            terrain=rules.terrain(window, env == "treadmill"),
                            selection=row.selection,
                            window=window,
                            distance_m=paired.total(
                                [member.summary.distance_m for member in scope.members]
                            ),
                            avg_hr_bpm=row.summary.avg_hr_bpm,
                            override_revision=revision
                            if any(
                                start < window.end and end > window.first for start, end, _ in edits
                            )
                            else None,
                        )
                    )
                    break
                else:
                    counts[size][(setting, reason)] += 1
    return points, counts


def preceding_distance(
    day: date, daily: Mapping[date, Sequence[float | None]], earliest: date
) -> float | None:
    if (day - earliest).days < 7:
        return None
    return paired.total(
        [
            distance
            for offset in range(1, 8)
            for distance in daily.get(day - timedelta(days=offset), [])
        ]
    )


def long_points(db: Connection, cat: Catalogue, first: date, through: date) -> Iterator[LongPoint]:
    blocked = event_sessions(db, cat, through)
    daily: dict[date, list[float | None]] = defaultdict(list)
    for row in cat.recordings.values():
        if row.local_date is not None:
            daily[row.local_date].append(row.summary.distance_m)
    earliest = min(daily, default=through)
    selected = [
        (scope, item)
        for scope, item in long_runs.catalogue(db, cat, through).values()
        if scope.day >= first and item.reasons and not item.race and scope.id not in blocked
    ]
    starts = {scope.id: scope.members[0].summary.start_at_utc for scope, _ in selected}
    for detail in long_runs.analyses(db, selected):
        item, drift = detail.item, detail.drift
        recorded = cat.recordings.get(drift_id) if (drift_id := detail.drift_recording) else None
        source = recorded or cat.recordings[item.id]
        env = environment(source)
        yield LongPoint(
            id=item.id,
            recording_id=drift_id,
            day=item.day,
            title=item.title,
            main_s=item.main_timer_s,
            late_elapsed_s=(recorded.summary.start_at_utc - starts[item.id]).total_seconds()
            + drift.late.end
            if recorded and drift.late
            else None,
            environment=env,
            tags=detail.item.tags,
            drift=drift,
            terrain=rules.terrain(drift.early, env == "treadmill") if drift.early else "unknown",
            preceding_distance_m=preceding_distance(item.day, daily, earliest),
            distance_m=item.whole_distance_m,
            avg_hr_bpm=source.summary.avg_hr_bpm,
        )


def comparable(first: LongPoint, second: LongPoint) -> bool:
    a, b = first.drift.early, second.drift.early
    late_a, late_b = first.drift.late, second.drift.late
    if not (
        a
        and b
        and late_a
        and late_b
        and a.hr
        and b.hr
        and a.pace_s_km
        and b.pace_s_km
        and first.main_s
        and second.main_s
        and first.drift.percent is not None
        and second.drift.percent is not None
        and first.environment == second.environment
        and first.terrain == second.terrain
        and first.terrain != "unknown"
        and set(first.tags) == set(second.tags)
    ):
        return False
    if first.terrain != "treadmill" and any(
        x is None or y is None or abs(x - y) > rules.GRADE
        for x, y in ((a.ascent_per_m, b.ascent_per_m), (a.descent_per_m, b.descent_per_m))
    ):
        return False
    return (
        abs(a.hr - b.hr) <= 5
        and abs(b.pace_s_km / a.pace_s_km - 1) <= 0.05
        and abs(second.main_s / first.main_s - 1) <= 0.2
        and abs((late_a.end - a.first) - (late_b.end - b.first)) <= 900
    )


def trace(db: Connection, cat: Catalogue, scope: long_runs.Scope, recording: UUID) -> Trace | None:
    main = next((m for m in scope.main if m.recording.id == recording and not m.ranges_stale), None)
    if main is None:
        return None
    row = main.recording
    samples, events = streams(db, [row.processing])
    chunks, _ = long_runs.recorded(
        main, samples.get(row.processing, []), events.get(row.processing, [])
    )
    result = []
    for chunk in chunks:
        start, end = chunk[0].first, chunk[-1].end
        ends = [p.end for p in chunk]
        # Non-overlapping display windows within a timer chunk keep pauses unsmoothed.
        step = max(60, int((end - start) // 240) + 1)
        for first in range(int(start), int(end) + 1, step):
            a, b = max(start, first), min(end, first + step)
            if a >= b:
                continue
            clipped = []
            hr_s = beats = 0.0
            for j in range(bisect_right(ends, a), len(chunk)):
                piece = chunk[j]
                if piece.first >= b:
                    break
                clipped.append(piece)
                if piece.hr is not None:
                    seconds = min(b, piece.end) - max(a, piece.first)
                    hr_s += seconds
                    beats += piece.hr * seconds
            measured = paired.measure(clipped, a, b)
            result.append(
                Segment(
                    first=a,
                    end=b,
                    pace=measured.moving_pace_s_km,
                    hr=beats / hr_s if hr_s >= (b - a) * paired.MIN_COVERAGE else None,
                )
            )
    origin, verified = rating_sources(cat).get(row.id, (row.id, True))
    rating = cat.recordings.get(origin) if verified and origin else None
    note = annotations.current(db, row.id)
    rpe = (
        sessions.effort(
            annotations.current(db, rating.id).rpe,
            rating.summary.workout_rpe_raw,
            rating.connect_evidence.get("directWorkoutRpe"),
        ).effective
        if rating
        else None
    )
    return Trace(
        recording_id=row.id,
        selection=row.selection,
        windows=result,
        gaps=[(a[-1].end, b[0].first) for a, b in zip(chunks, chunks[1:], strict=False)],
        phases=long_runs.trace(main),
        rpe=rpe,
        garmin_note=row.connect_evidence.get("description"),
        note=note.note,
    )
