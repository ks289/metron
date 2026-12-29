"""Build the same workout projection for historical reviews and committed imports."""

import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import batched
from statistics import median
from uuid import UUID

from metron.api.intensity import streams
from metron.api.load import rating_sources
from metron.api.sessions import Catalogue, catalogue
from metron.domain import classification as rules
from metron.domain import sessions
from metron.performance.reference import EXPONENT, equivalent
from metron.performance.reference import VERSION as REFERENCE_VERSION
from metron.persistence import classification, explorer, performance, zones
from metron.persistence import sessions as stored_sessions
from metron.persistence.database import Database
from metron.persistence.schema import Connection

BATCH_SIZE = 24
RACE_LOOKBACK = timedelta(days=365)
HISTORY_LOOKBACK = timedelta(days=84)
RACE_DISTANCES = {3_000_000, 5_000_000, 10_000_000, 21_097_500, 42_195_000}


@dataclass(frozen=True)
class Job:
    row: explorer.Recording
    scope: UUID
    input_key: str
    rpe: int | None
    context: rules.Context
    zone_revision: int | None
    race_day: date | None
    segments: tuple[sessions.Segment, ...]


@dataclass(frozen=True)
class Result:
    job: Job
    evidence: rules.Evidence

    @property
    def current(self) -> str:
        return self.job.row.purpose.effective or "Unspecified"

    @property
    def proposed(self) -> str:
        base = self.job.row.base_purpose
        suggested = self.evidence.proposal
        effective = suggested.purpose if suggested.status == "suggested" else base.effective
        return base.override or effective or "Unspecified"


def benchmark(
    row: explorer.Recording, history: list[explorer.Recording]
) -> tuple[float | None, float | None]:
    day = row.local_date
    if day is None:
        return None, None
    recent = [
        (r.summary.timer_duration_s, r.summary.distance_m)
        for r in history
        if r.local_date
        and day - HISTORY_LOOKBACK <= r.local_date < day
        and r.summary.timer_duration_s
        and r.summary.distance_m
    ]
    if len(recent) < 8:
        return None, None
    return median(item[0] for item in recent), median(item[1] for item in recent)


def jobs(
    db: Connection,
    cat: Catalogue,
    targets: set[UUID],
) -> Iterator[Job]:
    rows = cat.recordings
    ratings = dict(
        db.execute("""
        SELECT activity_id,rpe FROM metron.metron.activity_annotation
        QUALIFY row_number() OVER(PARTITION BY activity_id ORDER BY revision DESC)=1
    """).fetchall()
    )
    results = performance.read(db, limit=None)
    linked = defaultdict(set)
    for result in results:
        linked[result.activity_id].add("Race" if result.kind == "race" else "Time trial")
    zone_versions = zones.history(db)
    assignments = rating_sources(cat)
    side_members = {
        member.activity_id
        for group in cat.states.values()
        for member in group.members
        if member.role in {"warmup", "cooldown"}
    }
    history = [r for r in rows.values() if r.id not in side_members]
    for row in sorted((rows[i] for i in targets), key=lambda r: (r.summary.start_at_utc, r.id)):
        scope = cat.owner_ids.get(row.id, row.id)
        group = cat.states.get(scope)
        members = group.members if group else ()
        member = next((m for m in members if m.activity_id == row.id), None)
        segments = tuple(
            segment
            for segment in (member.segments if member else ())
            if segment.selection == row.selection and segment.processing_id == row.processing
        )
        day = row.local_date
        anchor = next(
            (
                r
                for r in results
                if day
                and r.kind == "race"
                and r.timing != "unknown"
                and r.distance_mm in RACE_DISTANCES
                and day - RACE_LOOKBACK <= r.event_day < day
                and 1.5 < (r.distance_mm / r.finish_ms) < 8
            ),
            None,
        )
        race_pace = None
        if anchor:
            mark = anchor.mark()
            # Invert the existing Riegel formula to find the equivalent one-hour pace.
            distance = mark.distance_m * (3600 / mark.time_s) ** (1 / EXPONENT)
            race_pace = equivalent(mark, distance).pace
        zone = zones.effective(zone_versions, "hr", day)
        rating_id, verified = assignments.get(row.id, (row.id, True))
        source = rows.get(rating_id) if rating_id is not None and verified else None
        effort = (
            sessions.effort(
                ratings.get(source.id),
                source.summary.workout_rpe_raw,
                source.connect_evidence.get("directWorkoutRpe"),
            ).effective
            if source
            else None
        )
        own_rpe = ratings.get(row.id)
        explicit, reason = row.base_purpose.suggested, row.base_purpose.reason
        if reason == "fit_work_and_recovery":
            explicit = None
        if len(linked[row.id]) == 1:
            explicit, reason = next(iter(linked[row.id])), "linked_result"
        elif member and member.role in {"warmup", "cooldown"}:
            explicit = "Warm-up" if member.role == "warmup" else "Cool-down"
            reason = "session_member_role"
        typical_duration, typical_distance = benchmark(row, history)
        context = rules.Context(
            row.summary.timer_duration_s,
            row.summary.distance_m,
            effort,
            row.summary.avg_hr_bpm,
            race_pace,
            zone.lt1 if zone else None,
            zone.lt2 if zone else None,
            typical_duration,
            typical_distance,
            explicit,
            reason,
        )
        inputs = (
            rules.VERSION,
            rules.STRUCTURE_METHOD,
            REFERENCE_VERSION,
            row.selection,
            row.processing,
            scope,
            group.revision if group else None,
            tuple((m.activity_id, m.role, rows[m.activity_id].selection) for m in members),
            own_rpe,
            context,
            segments,
            (anchor.result_id, anchor.revision) if anchor else None,
            zone.revision if zone else None,
        )
        yield Job(
            row,
            scope,
            hashlib.sha256(repr(inputs).encode()).hexdigest(),
            own_rpe,
            context,
            zone.revision if zone else None,
            anchor.event_day if anchor else None,
            segments,
        )


def evaluate(db: Connection, cat: Catalogue, batch: tuple[Job, ...]) -> Iterator[Result]:
    samples, events = streams(db, [job.row.processing for job in batch])
    for job in batch:
        row = job.row
        structure = rules.structure(
            cat.facts[row.id],
            samples.get(row.processing, []),
            events.get(row.processing, []),
            stored_sessions.laps(db, row),
            job.segments,
        )
        proposal = rules.classify(job.context, structure)
        if row.base_purpose.reason == "fit_work_and_recovery" and proposal.purpose not in {
            "Intervals",
            "Tempo",
        }:
            proposal = rules.Proposal(
                purpose="Intervals", status="suggested", reason="fit_work_and_recovery"
            )
        yield Result(
            job,
            rules.Evidence(
                proposal=proposal,
                structure=structure,
                rpe=job.context.rpe,
                race_day=job.race_day,
                reference_pace_s_km=job.context.race_pace,
                hr_zone_revision=job.zone_revision,
            ),
        )


def run(
    owner: Database,
    *,
    first: date | None = None,
    last: date | None = None,
    apply: bool = False,
    new_only: bool = False,
) -> tuple[Counter, list[Result]]:
    with owner.read() as db:
        saved = dict(
            db.execute(f"SELECT activity_id,input_key FROM {classification.TABLE}").fetchall()
        )
        targets = set(saved)
        if new_only:
            targets.update(
                r[0]
                for r in db.execute("""
                SELECT activity_id FROM metron.metron.activity_selection s
                WHERE selected_at >= (
                    SELECT applied_at FROM metron.metron.schema_migration
                    WHERE name='0015_workout_classification.sql'
                )
            """).fetchall()
            )
            if not targets:
                return Counter(), []
        captured = db.execute("SELECT current_timestamp").fetchall()[0][0]
        valid = (
            {
                row[0]
                for row in db.execute(
                    "SELECT activity_id FROM (" + classification.CURRENT_PROJECTION + ")",
                    [rules.VERSION],
                ).fetchall()
            }
            if apply
            else set()
        )
        cat = catalogue(db, owner)
        if not new_only:
            targets = {
                row.id
                for row in cat.recordings.values()
                if (not first or row.local_date and first <= row.local_date)
                and (not last or row.local_date and row.local_date <= last)
            }
            scopes = {cat.owner_ids.get(identifier, identifier) for identifier in targets}
            targets.update(
                identifier for identifier, scope in cat.owner_ids.items() if scope in scopes
            )
        pending = list(jobs(db, cat, targets))
        waiting = [
            job
            for job in pending
            if not apply or job.row.id not in valid or saved.get(job.row.id) != job.input_key
        ]
        results = [
            result
            for batch in batched(waiting, BATCH_SIZE, strict=False)
            for result in evaluate(db, cat, batch)
        ]
    counts = Counter(examined=len(pending), reused=len(pending) - len(waiting))
    for result in results:
        counts[result.evidence.proposal.status] += 1
        counts["current_unspecified"] += result.current == "Unspecified"
        counts["proposed_unspecified"] += result.proposed == "Unspecified"
        counts["effective_changes"] += result.current != result.proposed
    if apply:
        for batch in batched(results, BATCH_SIZE, strict=False):
            with owner.write() as db:
                for result in batch:
                    job = result.job
                    classification.save(
                        db,
                        job.row.id,
                        job.row.selection,
                        job.input_key,
                        job.row.local_date,
                        job.scope,
                        job.rpe,
                        captured,
                        result.evidence,
                    )
    return counts, results
