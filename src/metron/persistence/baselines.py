"""Append-only baseline snapshots and links to immutable race revisions."""

from datetime import date, datetime
from uuid import UUID

from metron.performance import baselines as model
from metron.persistence import performance
from metron.persistence.schema import Connection

TABLE = "metron.metron.baseline_snapshot"
COMPARISONS = "metron.metron.baseline_comparison"
COLUMNS = (
    "snapshot_id, saved_at, saved_day, timezone, event_day, distance_mm, goal_ms, method, baselines"
)


def hydrate(db: Connection, rows: list[tuple]) -> list[model.Snapshot]:
    snapshots = {}
    fields = COLUMNS.split(", ")
    for row in rows:
        values = dict(zip(fields, row, strict=True))
        values["baselines"] = model.ENTRIES.validate_json(values["baselines"])
        snapshot = model.Snapshot(**values, comparisons=[])
        snapshots[snapshot.snapshot_id] = snapshot
    if not snapshots:
        return []
    result_columns = ", ".join(f"r.{name}" for name in performance.COLUMNS.split(", "))
    comparisons = db.execute(
        f"""SELECT c.snapshot_id, c.revision, c.compared_at, {result_columns}
            FROM {COMPARISONS} c JOIN {performance.TABLE} r
              ON c.result_id=r.result_id AND c.result_revision=r.revision
            WHERE c.snapshot_id=ANY(?) ORDER BY c.revision DESC""",
        [list(snapshots)],
    ).fetchall()
    for identifier, revision, compared_at, *values in comparisons:
        [result] = performance.result_rows([values])
        snapshot = snapshots[identifier]
        snapshot.comparisons.append(
            model.Comparison(
                revision=revision,
                compared_at=compared_at,
                result=result,
                errors=model.errors(snapshot.baselines, result),
            )
        )
    return list(snapshots.values())


def find(db: Connection, identifier: UUID) -> model.Snapshot | None:
    rows = db.execute(f"SELECT {COLUMNS} FROM {TABLE} WHERE snapshot_id=?", [identifier]).fetchall()
    return next(iter(hydrate(db, rows)), None)


def page(db: Connection, offset: int, limit: int) -> list[model.Snapshot]:
    return hydrate(
        db,
        db.execute(
            f"""SELECT {COLUMNS} FROM {TABLE}
                ORDER BY saved_at DESC, snapshot_id DESC LIMIT ? OFFSET ?""",
            [limit, offset],
        ).fetchall(),
    )


def insert(
    db: Connection,
    identifier: UUID,
    instant: datetime,
    day: date,
    timezone: str,
    event_day: date,
    distance_mm: int,
    goal_ms: int | None,
) -> model.Snapshot:
    rows = model.choose(performance.through(db, day, instant), day, distance_mm / 1000, goal_ms)
    db.execute(
        f"INSERT INTO {TABLE} ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            identifier,
            instant,
            day,
            timezone,
            event_day,
            distance_mm,
            goal_ms,
            model.METHOD,
            model.ENTRIES.dump_json(rows).decode(),
        ],
    )
    return model.Snapshot(
        snapshot_id=identifier,
        saved_at=instant,
        saved_day=day,
        timezone=timezone,
        event_day=event_day,
        distance_mm=distance_mm,
        goal_ms=goal_ms,
        method=model.METHOD,
        baselines=rows,
        comparisons=[],
    )


def compare(
    db: Connection,
    snapshot: model.Snapshot,
    result: performance.Result,
    instant: datetime,
) -> model.Snapshot:
    revision = len(snapshot.comparisons) + 1
    db.execute(
        f"INSERT INTO {COMPARISONS} VALUES (?,?,?,?,?)",
        [snapshot.snapshot_id, revision, instant, result.result_id, result.revision],
    )
    snapshot.comparisons.insert(
        0,
        model.Comparison(
            revision=revision,
            compared_at=instant,
            result=result,
            errors=model.errors(snapshot.baselines, result),
        ),
    )
    return snapshot
