"""Read selected recordings and their attached evidence in one snapshot."""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby
from math import isfinite
from statistics import median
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


SMOOTH_WINDOW_S = 15
SMOOTH_MAX_GAP_S = 5
MIN_WINDOW_SAMPLES = 3


def signal_points(rows, start: datetime, *, pace: bool, max_gap_s: int = 1):
    """Keep timer transitions and invalid timestamp order as hard breaks."""
    points = []
    segment = 0
    last_value_time = last_row_time = None
    previous_event = None
    for seq, stamp, value, paused, event in rows:
        elapsed = (stamp - start).total_seconds() if stamp else None
        if (
            elapsed is None
            or elapsed < 0
            or paused
            or (last_row_time is not None and elapsed <= last_row_time)
            or (last_value_time is not None and event != previous_event)
        ):
            segment += 1
            last_value_time = None
        last_row_time = elapsed
        if elapsed is None or elapsed < 0 or paused:
            continue
        if value is None or not isfinite(value) or (pace and value <= 0):
            if max_gap_s == 1:
                segment += 1
                last_value_time = None
            continue
        measured = 1000 / value if pace else value
        if not isfinite(measured):
            continue
        if last_value_time is not None and elapsed - last_value_time > max_gap_s:
            segment += 1
        points.append(Point(seq, elapsed, measured, segment))
        last_value_time = elapsed
        previous_event = event
    return points


def window_medians(points: list[Point]) -> list[Point]:
    """Summarise full-resolution, timer-active samples in aligned elapsed windows."""
    result = []
    line = -1
    for _, segment in groupby(points, key=lambda point: point.segment):
        line += 1
        previous_window = None
        for index, window in groupby(
            segment, key=lambda point: int(point.elapsed_s // SMOOTH_WINDOW_S)
        ):
            group = list(window)
            if len(group) < MIN_WINDOW_SAMPLES:
                continue
            if previous_window is not None and index != previous_window + 1:
                line += 1
            result.append(
                Point(
                    group[0].seq,
                    median(point.elapsed_s for point in group),
                    median(point.value for point in group),
                    line,
                )
            )
            previous_window = index
    return result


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
