"""Adapt selected sessions and measured work to deterministic comparisons."""

from dataclasses import dataclass, replace
from datetime import timedelta
from uuid import UUID

from metron.api.intensity import streams
from metron.api.load import rating_sources
from metron.api.sessions import Catalogue, stale
from metron.domain import sessions
from metron.domain.classification import Block
from metron.domain.training_insights import Prescription
from metron.persistence import annotations, explorer, indoor
from metron.persistence import sessions as saved_sessions
from metron.persistence.schema import Connection


@dataclass(frozen=True)
class Workout:
    anchor: UUID
    row: explorer.Recording
    prescription: Prescription
    blocks: tuple[Block, ...]
    lap_work: tuple[tuple[float, float, int | None], ...] = ()
    sequences: tuple[int, ...] = ()


@dataclass(frozen=True)
class Execution:
    work_s: float | None
    work_m: float | None
    pace_s_km: float | None
    hr: float | None
    hr_s: float
    rpe: float | None
    rep_spread_s_km: float | None
    corrected: bool = False


def environment(row: explorer.Recording) -> str:
    if row.summary.subtype == "treadmill" or row.summary.indoor is True:
        return "treadmill" if row.summary.subtype == "treadmill" else "indoor"
    if row.summary.subtype in ("street", "trail"):
        return row.summary.subtype
    return "outdoor" if row.summary.indoor is False else "unknown"


def lap_pattern(db: Connection, row: explorer.Recording):
    # Compare recorded lap summaries even when FIT timestamps cannot pin a chart
    # segment. Require moving recoveries and enough of the recording to reconcile.
    laps = db.execute(
        """
        SELECT distance_m,timer_s,avg_hr_bpm,seq,intensity FROM metron.metron.activity_lap
        WHERE processing_id=? ORDER BY seq
    """,
        [row.processing],
    ).fetchall()
    timer = row.summary.timer_duration_s
    if not timer or abs(sum(t or 0 for _, t, *_ in laps) - timer) > max(5, timer * 0.04):
        return (), (), ()
    # Explicit work/recovery labels take priority over the distance heuristic.
    marked = any(lap[4] == "active" for lap in laps) and any(
        lap[4] in ("recovery", "rest") for lap in laps
    )
    main = [
        (i, d, t, hr)
        for i, (d, t, hr, _, label) in enumerate(laps)
        if d and t and (label == "active" if marked else d >= 300 and t >= 45)
    ]
    if marked and any(label == "active" and (not d or not t) for d, t, _, _, label in laps):
        return (), (), ()
    if len(main) < 3:
        return (), (), ()
    recoveries = []
    for (i, d, t, _), (j, _, _, _) in zip(main, main[1:], strict=False):
        mid = laps[i + 1 : j]
        seconds = sum(s or 0 for _, s, *_ in mid)
        metres = sum(m or 0 for m, *_ in mid)
        if not 20 <= seconds <= 360 or not 0 < metres / seconds < d / t * 0.8:
            return (), (), ()
        recoveries.append(seconds)
    return (
        tuple((d, t, hr) for _, d, t, hr in main),
        tuple(recoveries),
        tuple(laps[i][3] for i, *_ in main),
    )


def prepare(db: Connection, cat: Catalogue, anchor: UUID) -> Workout | None:
    state = cat.states.get(anchor)
    members = state.members if state else ()
    if members and not sessions.proves_chronology([cat.facts[m.activity_id] for m in members]):
        return None
    mains = [
        m
        for m in members
        if m.role in sessions.MAIN_ROLES or any(s.role in sessions.MAIN_ROLES for s in m.segments)
    ]
    if members and len(mains) != 1:
        return None
    member = mains[0] if mains else None
    row = cat.recordings[member.activity_id if member else anchor]
    purpose = row.purpose.effective
    if purpose in {"Race", "Time trial", "Warm-up", "Cool-down", "Easy long run", "Long run"}:
        return None
    analysis = row.analysis.structure if row.analysis else None
    if member and member.segments:
        if any(stale(s, row) for s in member.segments):
            return None
        blocks = tuple(
            Block(start_s=s.start_s, end_s=s.end_s, role=s.role, lap=s.lap) for s in member.segments
        )
    else:
        blocks = analysis.blocks if analysis else ()
    if not member and analysis and analysis.shape in {"strides", "progression"}:
        return None

    work = tuple(b for b in blocks if b.role in sessions.MAIN_ROLES)
    recovery = tuple(b for b in blocks if b.role == "recovery")
    env = environment(row)
    if not (member and member.segments) and purpose == "Intervals":
        lap_work, lap_recovery, sequences = lap_pattern(db, row)
        if lap_work:
            return Workout(
                anchor,
                row,
                Prescription(
                    "repeats",
                    env,
                    "fit_lap",
                    tuple(d for d, _, _ in lap_work),
                    "metres",
                    lap_recovery,
                    "moving",
                ),
                (),
                lap_work,
                sequences,
            )
    if not work or len(work) > 60:
        return None
    if len(work) == 1 and not (analysis and analysis.shape == "steady" or member):
        return None
    laps = (
        {lap.seq: lap for lap in saved_sessions.laps(db, row)}
        if any(b.lap is not None for b in work + recovery)
        else {}
    )
    lap_work = [laps.get(b.lap) if b.lap is not None else None for b in work]
    use_metres = len(work) > 1 and all(lap and lap.distance_m for lap in lap_work)
    lengths = tuple(
        lap.distance_m
        if use_metres and lap and lap.distance_m
        else lap.timer_s
        if lap and lap.timer_s
        else b.end_s - b.start_s
        for b, lap in zip(work, lap_work, strict=True)
    )
    rest = tuple(
        lap.timer_s if (lap := laps.get(b.lap)) and lap.timer_s else b.end_s - b.start_s
        for b in recovery
    )
    # Verified lap distances can identify moving recoveries independently of pace.
    moving = all(
        (lap := laps.get(b.lap)) and lap.distance_m and lap.distance_m > 15 for b in recovery
    )
    basis = (
        "fit_lap"
        if all(lap and lap.distance_m and lap.timer_s for lap in lap_work)
        else ("sample_distance" if env != "treadmill" else "unknown")
    )
    return Workout(
        anchor,
        row,
        Prescription(
            "repeats" if len(work) > 1 else "continuous",
            env,
            basis,
            lengths,
            "metres" if use_metres else "seconds",
            rest,
            "moving" if moving or (analysis and analysis.method == "samples") else "unknown",
        ),
        work,
    )


def apply_actuals(db: Connection, w: Workout, parts: list[sessions.Slice]) -> bool:
    if not indoor.is_treadmill(w.row):
        return False
    edit = indoor.current(db, w.row)
    if not edit or not edit.paces or not indoor.matches(edit, w.row):
        return False
    indices = w.sequences if w.lap_work else tuple(b.lap for b in w.blocks)
    changed = False
    for i, (seq, part) in enumerate(zip(indices, parts, strict=True)):
        if seq is not None and seq in edit.paces and part.timer_s:
            metres = part.timer_s * 1000 / edit.paces[seq]
            parts[i] = replace(
                part,
                distance_m=metres,
                distance_complete=True,
                paired_s=part.timer_s,
                paired_m=metres,
            )
            changed = True
    return changed


def executions(
    db: Connection,
    cat: Catalogue,
    workouts: list[Workout],
) -> dict[UUID, tuple[Execution, list[sessions.Slice]]]:
    ids = [w.row.processing for w in workouts if w.blocks]
    samples, events = streams(db, ids) if ids else ({}, {})
    assigned = rating_sources(cat)
    values = {}
    for w in workouts:
        row = w.row
        chosen, chronology = assigned.get(row.id, (row.id, True))
        effort = cat.recordings.get(chosen) if chosen is not None and chronology else None
        rpe = (
            sessions.effort(
                annotations.current(db, effort.id).rpe, effort.summary.workout_rpe_raw, None
            ).effective
            if effort
            else None
        )
        if w.lap_work:
            parts = [
                sessions.Slice(t, d, True, t, d, t if hr else 0, t * hr if hr else 0)
                for d, t, hr in w.lap_work
            ]
        else:
            measures = sessions.Measurements(
                cat.facts[row.id], samples.get(row.processing, []), events.get(row.processing, [])
            )
            lap_index = (
                {lap.seq: lap for lap in saved_sessions.laps(db, row)}
                if any(b.lap is not None for b in w.blocks)
                else {}
            )
            parts = [
                measures.measure(
                    sessions.Segment(
                        start_s=b.start_s,
                        end_s=b.end_s,
                        role=b.role,
                        selection=row.selection,
                        processing_id=row.processing,
                        lap=b.lap,
                    ),
                    lap_index.get(b.lap),
                )
                for b in w.blocks
            ]
        corrected = apply_actuals(db, w, parts)
        metrics = sessions.combine(parts)
        pace = metrics.pace_s_km if metrics.pace_complete else None
        # For sampled boundaries the existing metric requires paired coverage throughout.
        rep_paces = [
            1000 * p.paired_s / p.paired_m for p in parts if p.paired_m and p.distance_complete
        ]
        spread = max(rep_paces) - min(rep_paces) if len(rep_paces) == len(parts) > 1 else None
        values[w.anchor] = (
            Execution(
                metrics.timer_s if metrics.timer_complete else None,
                metrics.distance_m if metrics.distance_complete else None,
                pace,
                metrics.hr_bpm
                if metrics.timer_s and metrics.hr_s >= 0.8 * metrics.timer_s
                else None,
                metrics.hr_s,
                rpe,
                spread,
                corrected,
            ),
            parts,
        )
    return values


def earlier(cat: Catalogue, anchor: UUID, weeks: int) -> list[UUID]:
    focus = cat.facts[anchor].start
    first = focus - timedelta(weeks=weeks)
    eligible = []
    for uid, fact in cat.facts.items():
        if not first <= fact.start < focus or cat.owner_ids.get(uid, uid) != uid:
            continue
        state = cat.states.get(uid)
        ends = (
            [cat.facts[m.activity_id].end for m in state.members]
            if state and state.members
            else [fact.end]
        )
        if all(end is not None and end <= focus for end in ends):
            eligible.append(uid)
    return eligible
