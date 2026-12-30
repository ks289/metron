"""Read selected recordings and their attached evidence in one snapshot."""

import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import groupby
from math import isfinite
from statistics import median
from uuid import UUID

from metron.domain import classification, recording_purpose
from metron.domain.summary import Summary
from metron.ingestion.garmin import connect
from metron.persistence import activities
from metron.persistence.classification import CURRENT_PROJECTION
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
    source_title: str | None
    purpose: recording_purpose.Purpose
    base_purpose: recording_purpose.Purpose
    analysis: classification.Evidence | None = None
    listing_environment: str | None = None


def read_recordings(db: Connection, owner: Database, identifier: UUID | None = None):
    cursor = db.execute(
        CURRENT
        + """SELECT s.activity_id,s.selection_no,c.local_offset_s,o.page_id,
        o.position,o.evidence,n.purpose,coalesce(w.work_steps,0),coalesce(w.rest_steps,0),q.payload,a.*"""
        + FROM_SELECTED
        + """LEFT JOIN (
            SELECT activity_id,purpose,rpe FROM metron.metron.activity_annotation
            QUALIFY row_number() OVER (PARTITION BY activity_id ORDER BY revision DESC)=1
        ) n USING(activity_id)
        LEFT JOIN (
            WITH laps AS (
                SELECT processing_id,seq,CASE
                    WHEN workout_step_index IS NOT NULL AND intensity IN ('active','interval')
                        THEN 'work'
                    WHEN workout_step_index IS NOT NULL AND intensity IN ('rest','recovery')
                        THEN 'rest' END AS role
                FROM metron.metron.activity_lap
            ), transitions AS (
                SELECT processing_id,role,
                    lag(role) OVER (PARTITION BY processing_id ORDER BY seq) previous
                FROM laps
            )
            SELECT processing_id,count(*) FILTER(WHERE role='work') work_steps,
                count(*) FILTER(WHERE role='rest') rest_steps
            FROM transitions WHERE role IS DISTINCT FROM previous GROUP BY processing_id
        ) w USING(processing_id) LEFT JOIN ("""
        + CURRENT_PROJECTION
        + """) q ON q.activity_id=s.activity_id AND q.selection_no=s.selection_no
            AND q.local_rpe IS NOT DISTINCT FROM n.rpe
        WHERE (? IS NULL OR s.activity_id=?) ORDER BY a.start_at_utc DESC,s.activity_id DESC""",
        [classification.VERSION, identifier, identifier],
    )
    fields = [col[0] for col in cursor.description[10:]]
    pages = {}
    for (
        aid,
        selection,
        offset,
        page,
        index,
        raw,
        override,
        work,
        rest,
        analysis_json,
        *values,
    ) in cursor.fetchall():
        data = dict(zip(fields, values, strict=True))
        processing = data.pop("processing_id")
        summary = Summary.model_validate(data)
        evidence = json.loads(raw) if raw else {}
        day, date_source = None, "unknown"
        listing_environment = None
        if page:
            if page not in pages:
                pages[page] = connect.decode(owner.payload(activities.artifact(db, page)), list)
            listing = pages[page][index]
            day = date.fromisoformat(listing["startTimeLocal"][:10])
            listing_environment = connect.route_environment(listing)
            date_source = "selected_listing"
            summary = connect.overlay(summary, raw)
        elif offset is not None:
            day = (summary.start_at_utc + timedelta(seconds=offset)).date()
            date_source = "fit_offset"
        source = evidence.get("name")
        source_title = source.strip() if isinstance(source, str) and source.strip() else None
        base = recording_purpose.propose(source_title, work, rest, override)
        analysis = (
            classification.Evidence.model_validate_json(analysis_json) if analysis_json else None
        )
        purpose = base
        if analysis and analysis.proposal.status == "suggested":
            proposal = analysis.proposal
            purpose = replace(
                base,
                suggested=proposal.purpose,
                effective=override or proposal.purpose,
                reason=proposal.reason,
                method=classification.VERSION,
            )
        title = recording_purpose.name(summary.distance_m, purpose, day, summary.start_at_utc)
        yield Recording(
            aid,
            selection,
            processing,
            summary,
            day,
            date_source,
            title,
            evidence,
            source_title,
            purpose,
            base,
            analysis,
            listing_environment,
        )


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
