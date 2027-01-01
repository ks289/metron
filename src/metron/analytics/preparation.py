"""Read-only projection of archived training into preparation work blocks."""

from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import date, timedelta
from itertools import batched

from metron.analytics import long_runs, workout_comparison
from metron.api.intensity import streams
from metron.api.load import rating_sources
from metron.api.sessions import Catalogue
from metron.domain import sessions as domain
from metron.domain.classification import Block
from metron.domain.long_runs import Piece
from metron.performance import preparation as model
from metron.performance.reference import LADDER, Mark
from metron.persistence import annotations, indoor, trend_history, zones
from metron.persistence import sessions as saved_sessions
from metron.persistence.performance import Result
from metron.persistence.schema import Connection


def schedule(db: Connection, cat: Catalogue, scope: long_runs.Scope, main: long_runs.Main):
    row = main.recording
    structure = row.analysis.structure if row.analysis else None
    if main.selected:
        return main.selected, "Reviewed segments"
    if row.purpose.effective == "Intervals" and not scope.main[0].selected:
        workout = workout_comparison.prepare(db, cat, scope.id)
        if workout and workout.row.id == row.id and workout.lap_work:
            laps = {lap.seq: lap for lap in saved_sessions.laps(db, row)}
            if all(seq in laps for seq in workout.sequences):
                blocks = tuple(
                    Block(start_s=laps[seq].start_s, end_s=laps[seq].end_s, role="work", lap=seq)
                    for seq in workout.sequences
                    if seq is not None
                )
                recoveries = tuple(
                    Block(start_s=lap.start_s, end_s=lap.end_s, role="recovery", lap=lap.seq)
                    for lap in laps.values()
                    if lap.label == "recovery"
                    and blocks[0].start_s < lap.start_s < blocks[-1].end_s
                )
                return blocks + recoveries, "Recorded work laps"
    if structure and structure.blocks:
        source = "Recorded workout structure" if structure.method == "fit" else "Inferred structure"
        return structure.blocks, source
    return (), "Observed samples"


def clip(piece: Piece, first: float, end: float, override: float | None) -> Piece:
    start, stop = max(first, piece.first), min(end, piece.end)
    seconds = stop - start
    metres = (
        seconds * 1000 / override
        if override
        else piece.metres * seconds / piece.seconds
        if piece.metres is not None
        else None
    )
    return replace(piece, first=start, end=stop, metres=metres)


def blocks(
    db: Connection,
    cat: Catalogue,
    scope: long_runs.Scope,
    main: long_runs.Main,
    samples,
    events,
    is_long: bool,
):
    if main.ranges_stale:
        return []
    row = main.recording
    chunks, _ = long_runs.recorded(main, samples, events)
    pieces = [p for chunk in chunks for p in chunk]
    if not pieces:
        return []
    boundaries, source = schedule(db, cat, scope, main)
    edit = indoor.current(db, row) if indoor.is_treadmill(row) else None
    corrections = edit.paces if edit and indoor.matches(edit, row) else {}
    purpose = row.purpose.effective
    fallback = (
        "main"
        if is_long or purpose in {"Steady", "Progression", "Tempo", "Marathon pace"}
        else "background"
    )
    if boundaries:
        fallback = "background"
    output = []
    first = pieces[0].first

    def add(start: float, end: float, role: str, override=None):
        active = tuple(
            clip(p, start, end, override) for p in pieces if p.first < end and start < p.end
        )
        if active:
            output.append(
                model.Work(
                    row.id, start, end, "Athlete override" if override else source, role, active
                )
            )

    for b in sorted(boundaries, key=lambda b: b.start_s):
        if b.end_s <= first:
            continue
        if first < b.start_s:
            add(first, b.start_s, fallback)
        role = (
            "strides"
            if row.analysis and row.analysis.structure.shape == "strides" and b.role == "work"
            else b.role
        )
        if role == "main" and not is_long and purpose in {"Easy", "Recovery", "Unspecified"}:
            role = "background"
        override = corrections.get(b.lap) if b.lap is not None and role in model.MAIN else None
        add(max(first, b.start_s), b.end_s, role, override)
        first = b.end_s
    if first < pieces[-1].end:
        add(first, pieces[-1].end, fallback)
    return output


def collect(
    db: Connection, cat: Catalogue, first: date, last: date, results: list[Result]
) -> Iterator[model.Session]:
    blocked = {cat.owner_ids.get(r.activity_id, r.activity_id) for r in results if r.activity_id}
    scopes = [
        (scope, item)
        for scope, item in long_runs.catalogue(db, cat, last).values()
        if first <= scope.day and not scope.race and scope.id not in blocked
    ]
    ratings = rating_sources(cat)
    for batch in batched(scopes, 12, strict=False):
        samples, events = streams(
            db, [m.recording.processing for scope, _ in batch for m in scope.main]
        )
        for scope, item in batch:
            main = scope.main[0].recording
            rating, verified = ratings.get(main.id, (main.id, True))
            source = cat.recordings.get(rating) if verified and rating else None
            rpe = (
                domain.effort(
                    annotations.current(db, source.id).rpe,
                    source.summary.workout_rpe_raw,
                    source.connect_evidence.get("directWorkoutRpe"),
                ).effective
                if source
                else None
            )
            yield model.Session(
                scope.id,
                scope.day,
                item.title,
                scope.purpose,
                scope.environment,
                item.whole_timer_s,
                item.whole_distance_m,
                rpe,
                bool(item.reasons),
                [
                    work
                    for m in scope.main
                    for work in blocks(
                        db,
                        cat,
                        scope,
                        m,
                        samples.get(m.recording.processing, []),
                        events.get(m.recording.processing, []),
                        bool(item.reasons),
                    )
                ],
            )


def bands(
    distance: float,
    sessions: Sequence[model.Session],
    results: list[Result],
    versions: list[zones.Version],
    width: float,
    goal: Mark | None = None,
    *,
    equivalents: bool = False,
) -> dict[date, model.Band | None]:
    return {
        day: model.band_for(distance, day, results, versions, width, goal, equivalents=equivalents)
        for day in {s.day for s in sessions}
    }


def revision_key(db: Connection, through: date) -> str:
    # Snapshot key includes every append-only input outside the training history key.
    revisions = db.execute("""
        SELECT (SELECT count(*) FROM metron.metron.performance_revision),
               (SELECT count(*) FROM metron.metron.indoor_pace_revision),
               (SELECT count(*) FROM metron.metron.zone_revision),
               (SELECT count(*) FROM metron.metron.training_insight_review),
               (SELECT max(calculated_at) FROM metron.metron.workout_classification)
    """).fetchone()
    return trend_history.key(db, through, (model.VERSION, repr(revisions)))


def report(
    db: Connection,
    cat: Catalogue,
    first: date,
    results: list[Result],
    races: list[Result],
    race: Result | None,
    goal: Mark | None,
    equivalents: bool,
) -> model.Report:
    versions = zones.history(db)
    sessions = list(
        collect(
            db,
            cat,
            first - model.BUILD if goal else first,
            first + model.BUILD - timedelta(days=1),
            results,
        )
    )
    rows = []
    for rung in LADDER:
        reference_bands = bands(
            rung, sessions, results, versions, 0.03, goal, equivalents=equivalents
        )
        rows.append(
            model.summarize(
                rung,
                first,
                sessions,
                reference_bands,
                versions,
                compare_previous=goal is not None and (equivalents or rung == goal.distance_m),
            )
        )
    return model.Report(
        first=first,
        through=first + model.BUILD - timedelta(days=1),
        distance=rows[-1],
        rows=rows,
        races=races,
        conversion=model.race_review(race, results) if race else None,
    )
