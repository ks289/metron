"""Read selected recordings and their attached evidence in one snapshot."""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from metron.domain.summary import Summary
from metron.ingestion.garmin import connect
from metron.persistence import activities
from metron.persistence.database import Database
from metron.persistence.schema import Connection

CURRENT = """WITH selected AS (
    SELECT * FROM metron.metron.activity_selection
    QUALIFY row_number() OVER (PARTITION BY activity_id ORDER BY selection_no DESC)=1
)"""
FROM_SELECTED = """
    FROM selected s JOIN metron.metron.activity_summary a USING(processing_id)
    JOIN metron.metron.processing_run p USING(processing_id)
    LEFT JOIN metron.metron.detail_coverage c USING(processing_id)
    LEFT JOIN metron.metron.connect_selection cs USING(activity_id,selection_no)
    LEFT JOIN metron.metron.connect_observation o ON o.observation_id=cs.observation_id
"""


@dataclass(frozen=True)
class Recording:
    id: UUID
    selection: int
    processing: UUID
    summary: Summary
    local_date: date | None
    date_source: str
    title: str
    connect_evidence: dict


def read_recordings(db: Connection, owner: Database, identifier: UUID | None = None):
    cursor = db.execute(
        CURRENT
        + """SELECT s.activity_id,s.selection_no,c.local_offset_s,o.page_id,
        o.position,o.evidence,a.*"""
        + FROM_SELECTED
        + " WHERE (? IS NULL OR s.activity_id=?) ORDER BY a.start_at_utc DESC,s.activity_id DESC",
        [identifier, identifier],
    )
    fields = [col[0] for col in cursor.description[6:]]
    pages = {}
    for aid, selection, offset, page, index, raw, *values in cursor.fetchall():
        data = dict(zip(fields, values, strict=True))
        processing = data.pop("processing_id")
        summary = Summary.model_validate(data)
        evidence = json.loads(raw) if raw else {}
        day, source = None, "unknown"
        if page:
            if page not in pages:
                pages[page] = connect.decode(owner.payload(activities.artifact(db, page)), list)
            day = date.fromisoformat(pages[page][index]["startTimeLocal"][:10])
            source = "selected_listing"
            summary = connect.overlay(summary, raw)
        elif offset is not None:
            day = (summary.start_at_utc + timedelta(seconds=offset)).date()
            source = "fit_offset"
        title = evidence.get("name")
        if not isinstance(title, str) or not title.strip():
            title = "Treadmill run" if summary.subtype == "treadmill" else "Run"
        yield Recording(aid, selection, processing, summary, day, source, title, evidence)


def current(db, identifier):
    return db.execute(
        CURRENT
        + """SELECT s.selection_no,s.processing_id,a.start_at_utc
        FROM selected s JOIN metron.metron.activity_summary a USING(processing_id)
        WHERE s.activity_id=?""",
        [identifier],
    ).fetchone()


@dataclass(frozen=True)
class Point:
    seq: int
    elapsed_s: float
    value: float
    segment: int


def signal_points(rows, start: datetime, *, pace: bool):
    """Start a new line at missing data, pauses and discontinuous timestamps."""
    points = []
    segment = 0
    last = None
    previous_event = None
    for seq, stamp, value, paused, event in rows:
        if stamp is None or value is None or paused or (pace and value <= 0):
            segment += 1
            last = None
            continue
        elapsed = (stamp - start).total_seconds()
        if elapsed < 0:
            segment += 1
            last = None
            continue
        if last is not None and (elapsed <= last or elapsed - last > 1 or event != previous_event):
            segment += 1
        points.append(Point(seq, elapsed, 1000 / value if pace else value, segment))
        last = elapsed
        previous_event = event
    return points


def sample(points: list[Point], first: float, last: float, budget: int):
    if len(points) <= budget:
        return points
    buckets: dict[int, list[Point]] = {}
    count = budget // 4
    width = (last - first) / count or 1
    for point in points:
        key = min(count - 1, int((point.elapsed_s - first) / width))
        buckets.setdefault(key, []).append(point)
    # Preserve source order and original segment IDs, even when a bucket spans a break.
    kept = {
        p
        for group in buckets.values()
        for p in (
            group[0],
            group[-1],
            min(group, key=lambda p: p.value),
            max(group, key=lambda p: p.value),
        )
    }
    return sorted(kept, key=lambda p: p.seq)
