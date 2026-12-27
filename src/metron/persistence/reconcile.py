"""Offline reconciliation at recording grain. No writer or credential access."""

import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from importlib.metadata import version
from math import fsum
from uuid import UUID

from metron.ingestion.garmin import connect, independent
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import activities, backfill, garmin, sync
from metron.persistence import full_history as full
from metron.persistence.database import Database
from metron.persistence.requests import Resources
from metron.persistence.store import storage_root
from metron.persistence.verify import audit

METRICS = ("distance_m", "timer_s", "elapsed_s")
READY = {"new_recording", "duplicate", "approved"}


@dataclass(frozen=True)
class Scope:
    first: date | None = None
    last: date | None = None

    def __post_init__(self):
        if (self.first is None) != (self.last is None) or (
            self.first and self.last and self.first > self.last
        ):
            raise PilotError("invalid_range")

    def includes(self, day):
        return self.first is None or day is not None and self.first <= day <= self.last


@dataclass(frozen=True)
class Recording:
    activity: UUID
    processing: UUID
    artifact: UUID
    external: str | None
    day: date | None
    values: tuple
    counts: tuple


@dataclass
class Report:
    stats: Counter = field(default_factory=Counter)
    issues: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)
    private: list[str] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    checks: list[datetime] = field(default_factory=list)
    cutoff: int = 0
    decoder: str | None = None
    source_totals: dict = field(default_factory=dict)

    @property
    def code(self):
        return 1 if self.errors else 2 if self.issues else 0

    def flag(self, reason, handle, *, error=False):
        (self.errors if error else self.issues)[reason] += 1
        self.private.append(f"{reason} handle={handle}")


def totals(rows):
    result = {}
    for i, name in enumerate(METRICS):
        known = [r.values[i] for r in rows if r.values[i] is not None]
        result[name] = (fsum(known) if known else None, len(known), len(rows))
    return result


def selected(db, owner, report, scope):
    # Rank before joining any evidence. A pending processing run has no vote.
    rows = db.execute("""WITH current_selection AS (
        SELECT * FROM metron.metron.activity_selection
        QUALIFY row_number() OVER(PARTITION BY activity_id ORDER BY selection_no DESC)=1)
        SELECT s.activity_id,s.processing_id,p.artifact_id,i.external_id,
        a.start_at_utc,c.local_offset_s,a.distance_m,a.timer_duration_s,a.elapsed_duration_s,
        c.laps,c.samples,c.events,o.page_id,o.position,s.selection_no,o.evidence,o.detail_id,o.workout_id,g.owner_id
        FROM current_selection s
        JOIN metron.metron.processing_run p USING(processing_id)
        JOIN metron.metron.activity_summary a USING(processing_id)
        LEFT JOIN metron.metron.detail_coverage c USING(processing_id)
        LEFT JOIN metron.metron.source_identity i USING(activity_id)
        LEFT JOIN metron.metron.garmin_account g USING(account_id)
        LEFT JOIN metron.metron.connect_selection cs USING(activity_id,selection_no)
        LEFT JOIN metron.metron.connect_observation o ON o.observation_id=cs.observation_id
        ORDER BY s.activity_id""").fetchall()
    result = {}
    for (
        aid,
        pid,
        artifact,
        external,
        start,
        offset,
        distance,
        timer,
        elapsed,
        laps,
        samples,
        events,
        page_id,
        position,
        selection_number,
        evidence_json,
        detail_id,
        workout_id,
        owner_id,
    ) in rows:
        values = (distance, timer, elapsed)
        if aid in result:
            report.flag("multiple_provider_links", aid, error=True)
            continue
        day = None
        if page_id:
            page = connect.decode(owner.payload(activities.artifact(db, page_id)), list)
            entry = connect.Entry(page_id, position, page[position])
            day = date.fromisoformat(entry.row["startTimeLocal"][:10])
            detail = connect.decode(owner.payload(activities.artifact(db, detail_id)), dict)
            entry.validate(detail)
            workout = (
                connect.decode(owner.payload(activities.artifact(db, workout_id)), list)
                if workout_id
                else None
            )
            if (
                entry.owner() != owner_id
                or str(entry.row["activityId"]) != external
                or connect.evidence(entry.row, detail, workout) != evidence_json
            ):
                report.flag("detail_drift", aid, error=True)
            if scope.includes(day):
                evidence = json.loads(evidence_json)
                for key, value in zip(
                    ("distance", "duration", "elapsedDuration"), values, strict=True
                ):
                    other = evidence[key]
                    if other is None or value is None:
                        report.stats[key + "_incomparable"] += 1
                    elif other != value:
                        report.flag(key + "_source_difference", aid)
                        report.private.append(f"FIT={value} Connect={other} delta={other - value}")
                    else:
                        report.stats[key + "_matched"] += 1
        elif offset is not None:
            day = (start + timedelta(seconds=offset)).date()
        if day is None:
            report.flag("unknown_local_date", aid)
        if scope.includes(day):
            report.stats["prior_selections"] += selection_number - 1
        result[aid] = Recording(aid, pid, artifact, external, day, values, (laps, samples, events))
    return list(result.values())


def operations(db, report):
    """Yield stable leaves in publication order. A late refresh can revisit old dates."""
    rows = db.execute("""SELECT operation_id,kind,state
        FROM metron.metron.import_status_event
        WHERE kind IN ('plan','sync')
        QUALIFY row_number() OVER(PARTITION BY operation_id ORDER BY event_no DESC)=1
        ORDER BY event_no""").fetchall()
    for op, kind, state in rows:
        if kind == "plan" and state == "verified":
            scope, jobs = full.load(db, op)
            yield op, [j for j, _, _ in jobs], None, scope.expected
        elif kind == "sync" and state in sync.FINISHED:
            today = db.execute(
                "SELECT planned_day FROM metron.metron.sync_run WHERE sync_id=?", [op]
            ).fetchone()[0]
            yield op, sync.jobs(db, op), today, None
        else:
            report.flag("unpublished_" + kind, op)


def window(owner, db, part, op, today, owner_id):
    source = Resources(owner, part.batch, garmin.load(owner, part.batch), offline=True)
    entries = garmin._window_entries(source)
    backfill._compare(source, entries)
    if any(e.owner() != owner_id for e in entries.values()):
        raise PilotError("owner_conflict")
    days = {x: date.fromisoformat(e.row["startTimeLocal"][:10]) for x, e in entries.items()}
    items = db.execute(
        """SELECT external_id,state,item_id,observation_id FROM metron.metron.api_item
        WHERE batch_id=?""",
        [part.batch],
    ).fetchall()
    missing = set()
    if today:
        coverage = db.execute(
            "SELECT listed,checked_at FROM metron.metron.sync_coverage WHERE batch_id=?",
            [part.batch],
        ).fetchone()
        members = db.execute(
            """SELECT external_id,local_day,listed FROM metron.metron.sync_member
            WHERE sync_id=? AND batch_id=?""",
            [op, part.batch],
        ).fetchall()
        if (
            not coverage
            or coverage[0] != len(days)
            or days != {x: d for x, d, listed in members if listed}
        ):
            raise PilotError("coverage_drift")
        missing = {x for x, _, listed in members if not listed}
        checked = coverage[1]
    else:
        checked = db.execute(
            """SELECT max(started_at) FROM metron.metron.api_attempt
            WHERE batch_id=? AND kind='search'""",
            [part.batch],
        ).fetchone()[0]
    if {x for x, *_ in items} != days.keys() | missing:
        raise PilotError("membership_changed")
    for x, state, _, obs in items:
        if (state in READY or state in ("revision_review", "pending_review")) and not obs:
            raise PilotError("missing_observation")
        if (x in missing) != (state == "missing"):
            raise PilotError("missing_state_drift")
    return days, items, checked


@dataclass(frozen=True)
class Inventory:
    known: dict[str, date]
    days: dict[date, tuple[bool, bool, datetime]]
    unresolved: set[str]


def inventory(owner, db, scope, report):
    accounts = db.execute("SELECT owner_id FROM metron.metron.garmin_account").fetchall()
    if len(accounts) > 1:
        raise PilotError("owner_conflict")
    known = {}
    current = {}
    dates = {}
    baseline = False
    for op, jobs, today, expected in operations(db, report):
        seen = set()
        searched = set()
        previous = known.copy()
        unlisted = set()
        baseline |= expected is not None
        for job in jobs:
            for p in backfill.parts(db, job):
                if p.state not in ("verified", "review") or not accounts:
                    raise PilotError("unfinished_window")
                days, items, checked = window(owner, db, p, op, today, accounts[0][0])
                if seen.intersection(days):
                    raise PilotError("overlapping_ids")
                seen.update(days)
                for i in range((p.last - p.first).days + 1):
                    d = p.first + i * backfill.DAY
                    searched.add(d)
                    dates[d] = (d == today, d in days.values(), checked)
                for x, state, item, _ in items:
                    if x in days:
                        day = days[x]
                        if x in known and known[x] != day:
                            report.stats["date_moves"] += 1
                        known[x] = day
                        if scope.includes(day):
                            report.stats["observations"] += 1
                            if expected is not None:
                                report.stats["baseline_ids"] += 1
                                report.stats["previously_imported"] += state == "duplicate"
                            else:
                                report.stats["sync_observations"] += 1
                                report.stats["sync_duplicates"] += state == "duplicate"
                                report.stats["sync_new"] += state == "new_recording"
                    else:
                        unlisted.add(x)
                    current[x] = (state, item)
        # Compare across the entire operation so a moved ID is never counted as missing.
        if today and {x for x, d in previous.items() if d in searched} - seen - unlisted:
            raise PilotError("untracked_absence")
        if expected is not None and expected != len(seen):
            raise PilotError("history_count_drift")
    if not baseline:
        report.issues["unknown_baseline"] += 1
    unresolved = set()
    for x, (state, item) in current.items():
        if state not in READY | {"revision_review", "pending_review"}:
            unresolved.add(x)
            if scope.includes(known.get(x)):
                report.flag(state, item)
    # An outstanding decision survives later observations of the selected value.
    for item, x in db.execute("""SELECT item_id,external_id FROM metron.metron.api_item
        WHERE state='revision_review'""").fetchall():
        unresolved.add(x)
        if scope.includes(known.get(x)):
            report.flag("revision_review", item)
    for item, state in db.execute("""SELECT item_id,state FROM metron.metron.import_item
        WHERE state NOT IN ('approved','duplicate','new_recording','superseded')""").fetchall():
        report.flag("offline_" + state, item)
    for day, (provisional, occupied, checked) in dates.items():
        if scope.includes(day):
            report.checks.append(checked)
            report.stats["provisional_days" if provisional else "completed_days"] += 1
            report.stats["checked_empty_days"] += not occupied
    if scope.first and scope.last:
        holes = (scope.last - scope.first).days + 1 - len(report.checks)
    elif dates:
        holes = (max(dates) - min(dates)).days + 1 - len(dates)
    else:
        holes = 0
    if holes:
        report.issues["unchecked_days"] = holes
    return Inventory(known, dates, unresolved)


def deep_check(owner, db, rows, report):
    report.decoder = version("fitdecode")

    def bodies():
        for row in rows:
            yield owner.read_member(activities.artifact(db, row.artifact)).data

    sources = []
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = pool.map(independent.decode, bodies(), buffersize=6)
        for row, actual in zip(rows, results, strict=True):
            sources.append(actual)
            if actual.values != row.values:
                report.flag("fit_summary_drift", row.activity, error=True)
                report.private.append(f"FIT={actual.values} selected={row.values}")
            if row.counts[0] is None:
                report.flag("detail_unavailable", row.activity)
                continue
            if actual.counts != row.counts:
                report.flag("fit_count_drift", row.activity, error=True)
            rates = (
                db.execute(
                    """SELECT list(hr_bpm ORDER BY seq) FROM metron.metron.activity_sample
                WHERE processing_id=?""",
                    [row.processing],
                ).fetchone()[0]
                or []
            )
            warnings = db.execute(
                """SELECT first_seq,last_seq FROM metron.metron.processing_issue
                WHERE processing_id=? AND section='sample' AND field_name='heart_rate'
                AND code='invalid' ORDER BY first_seq""",
                [row.processing],
            ).fetchall()
            invalid = tuple(i for a, b in warnings for i in range(a, b + 1))
            if tuple(rates) != actual.heart_rates or invalid != actual.invalid:
                report.flag("fit_hr_drift", row.activity, error=True)
            report.stats["invalid_hr_samples"] += len(invalid)
            report.stats["hr_warning_ranges"] += len(warnings)
            report.stats["decoded"] += 1
    report.source_totals = totals(sources)
    if report.source_totals != report.totals:
        report.errors["aggregate_drift"] += 1


def reconcile(owner: Database, scope=Scope(), *, deep=False):
    report = Report()
    with owner.read() as db:
        report.errors.update(audit(storage_root(), db))
        if report.errors:
            return report
        report.cutoff = db.execute(
            "SELECT coalesce(max(event_no),0) FROM metron.metron.import_status_event"
        ).fetchall()[0][0]
        known = inventory(owner, db, scope, report).known
        all_rows = selected(db, owner, report, scope)
        links = {r.external: r for r in all_rows if r.external}
        for x in known.keys() & links.keys():
            if links[x].day != known[x] and (
                scope.includes(known[x]) or scope.includes(links[x].day)
            ):
                report.flag("selection_date_difference", links[x].activity)
        for x in known.keys() - links.keys():
            if scope.includes(known[x]):
                report.flag("no_selection", x)
        for x in links.keys() - known.keys():
            if scope.includes(links[x].day):
                report.flag("outside_inventory", links[x].activity)
        rows = [r for r in all_rows if scope.includes(r.day)]
        report.stats.update(
            selected=len(rows),
            offline_only=sum(r.external is None for r in rows),
            running_days=len({r.day for r in rows if r.day}),
            inventory_ids=sum(scope.includes(d) for d in known.values()),
        )
        report.totals = totals(rows)
        for name, (_, known_count, count) in report.totals.items():
            if known_count < count:
                report.issues[name + "_unavailable"] = count - known_count
        wrappers = dict(
            db.execute("""SELECT r.activity_id,count(DISTINCT a.object_id)
            FROM metron.metron.connect_observation o
            JOIN metron.metron.processing_run p USING(processing_id)
            JOIN metron.metron.source_revision r USING(revision_id)
            JOIN metron.metron.source_artifact a ON a.artifact_id=o.original_id
            JOIN metron.metron.activity_selection s ON s.activity_id=r.activity_id
                AND s.processing_id=p.processing_id
            WHERE s.selection_no=(SELECT max(selection_no) FROM metron.metron.activity_selection
                WHERE activity_id=s.activity_id) GROUP BY r.activity_id""").fetchall()
        )
        report.stats["multiple_wrappers"] = sum(wrappers.get(row.activity, 0) > 1 for row in rows)
        for name, i in (("laps", 0), ("samples", 1), ("timer_events", 2)):
            report.stats[name] = sum(r.counts[i] for r in rows if r.counts[i] is not None)
        if deep:
            deep_check(owner, db, rows, report)
    return report
