"""Append assessment revisions and retain evidence from the selected recording."""

from datetime import UTC, datetime
from uuid import UUID

from metron.api.intensity import streams
from metron.domain import assessments as model
from metron.domain import sessions
from metron.persistence import explorer, performance
from metron.persistence.database import Database
from metron.persistence.schema import Connection

TABLE = "metron.metron.assessment_revision"


class Conflict(Exception):
    pass


class InvalidEvidence(Exception):
    pass


def fields(record: model.Assessment) -> dict:
    return record.model_dump(include=set(model.Fields.model_fields))


def decode(rows: list[tuple]) -> list[model.Assessment]:
    return [model.Assessment.model_validate_json(row[0]) for row in rows]


def read(db: Connection, identifier: UUID, *, revision: int | None = None):
    return next(
        iter(
            decode(
                db.execute(
                    f"""SELECT payload FROM {TABLE}
            WHERE assessment_id=? AND (? IS NULL OR revision=?)
            ORDER BY revision DESC LIMIT 1""",
                    [identifier, revision, revision],
                ).fetchall()
            )
        ),
        None,
    )


def history(db: Connection, identifier: UUID, before: int | None, limit: int):
    return decode(
        db.execute(
            f"""SELECT payload FROM {TABLE}
        WHERE assessment_id=? AND (? IS NULL OR revision<?)
        ORDER BY revision DESC LIMIT ?""",
            [identifier, before, before, limit],
        ).fetchall()
    )


def page(db: Connection, family: model.Family | None, scope: str, offset: int, limit: int):
    return decode(
        db.execute(
            f"""WITH latest AS (
            SELECT assessment_id,payload FROM {TABLE}
            QUALIFY row_number() OVER (PARTITION BY assessment_id ORDER BY revision DESC)=1
        )
        SELECT payload FROM latest
        WHERE (? IS NULL OR json_extract_string(payload,'$.family')=?)
          AND (?='all' OR (
                json_extract_string(payload,'$.recording.id') IS NOT NULL
                OR json_extract_string(payload,'$.race.id') IS NOT NULL
          )=(?='linked'))
        ORDER BY json_extract_string(payload,'$.day') DESC, assessment_id
        LIMIT ? OFFSET ?""",
            [family, family, scope, scope, limit, offset],
        ).fetchall()
    )


def measurements(values: list[tuple[str, float | None, str]]) -> list[model.Observation]:
    return [
        model.Observation(metric=metric, value=value, unit=unit, source="recording")
        for metric, value, unit in values
        if value is not None and value > 0
    ]


def recording_evidence(
    db: Connection,
    owner: Database,
    entry: model.Fields,
    current: model.Assessment | None,
) -> model.RecordingEvidence | None:
    if entry.recording is None:
        return None
    ranges = [entry.bounds, *(stage.bounds for stage in entry.stages)]
    if current and current.recording == entry.recording and current.recording_evidence:
        pinned = current.recording_evidence
        old_ranges = {
            (stage.bounds.start_s, stage.bounds.end_s): evidence
            for stage, evidence in zip(current.stages, pinned.stages, strict=True)
            if stage.bounds
        }
        if current.bounds == entry.bounds and all(
            bound is None or (bound.start_s, bound.end_s) in old_ranges for bound in ranges[1:]
        ):
            return pinned.model_copy(
                update={
                    "stages": [
                        old_ranges[bound.start_s, bound.end_s] if bound else []
                        for bound in ranges[1:]
                    ]
                }
            )
    row = next(iter(explorer.read_recordings(db, owner, entry.recording.id)), None)
    if row is None:
        raise InvalidEvidence("assessment_unknown_recording")
    if row.selection != entry.recording.revision:
        raise Conflict("assessment_recording_changed")
    summary = row.summary
    if any(
        bound and (summary.elapsed_duration_s is None or bound.end_s > summary.elapsed_duration_s)
        for bound in ranges
    ):
        raise InvalidEvidence("assessment_range_outside_recording")
    measure = None
    if any(ranges):
        samples, events = streams(db, [row.processing])
        measure = sessions.Measurements(
            sessions.Recording(row.id, row.local_date, summary, row.purpose.effective),
            samples.get(row.processing, []),
            events.get(row.processing, []),
        )

    def segment(bound: model.Bounds | None) -> list[model.Observation]:
        if bound is None or measure is None:
            return []
        metrics = sessions.combine(
            [
                measure.measure(
                    sessions.Segment(
                        start_s=bound.start_s,
                        end_s=bound.end_s,
                        role="main",
                        selection=row.selection,
                        processing_id=row.processing,
                    )
                )
            ]
        )
        values = measurements(
            [
                ("elapsed", bound.end_s - bound.start_s, "s"),
                ("active", metrics.timer_s, "s"),
                ("distance", metrics.distance_m if metrics.distance_complete else None, "m"),
                ("pace", metrics.pace_s_km if metrics.pace_complete else None, "s/km"),
                ("hr", metrics.hr_bpm if metrics.hr_s else None, "bpm"),
            ]
        )
        return [
            value.model_copy(update={"notes": f"{metrics.hr_s:g} s of usable recorded HR."})
            if value.metric == "hr"
            else value
            for value in values
        ]

    whole = (
        segment(entry.bounds)
        if entry.bounds
        else measurements(
            [
                ("elapsed", summary.elapsed_duration_s, "s"),
                ("active", summary.timer_duration_s, "s"),
                ("distance", summary.distance_m, "m"),
                ("pace", summary.avg_speed_m_s * 3.6 if summary.avg_speed_m_s else None, "km/h"),
                ("hr", summary.avg_hr_bpm, "bpm"),
            ]
        )
    )
    return model.RecordingEvidence(
        title=row.title,
        date=row.local_date,
        processing=row.processing,
        observations=whole,
        stages=[segment(stage.bounds) for stage in entry.stages],
    )


def race_evidence(
    db: Connection,
    link: model.Link | None,
    current: model.Assessment | None,
) -> performance.Result | None:
    if link is None:
        return None
    if current and current.race == link:
        return current.race_evidence
    result = next(iter(performance.read(db, link.id, limit=1)), None)
    if result is None or result.timing == "unknown":
        raise InvalidEvidence("assessment_requires_timed_result")
    if result.revision != link.revision:
        raise Conflict("assessment_result_changed")
    return result


def save(
    db: Connection,
    owner: Database,
    identifier: UUID,
    expected: int,
    entry: model.Fields,
) -> model.Assessment:
    current = read(db, identifier)
    if current and fields(current) == entry.model_dump():
        return current
    revision = 0 if current is None else current.revision
    if revision != expected:
        raise Conflict("assessment_revision_changed")
    saved = model.Assessment(
        **entry.model_dump(),
        assessment_id=identifier,
        revision=revision + 1,
        saved_at=datetime.now(UTC),
        recording_evidence=recording_evidence(db, owner, entry, current),
        race_evidence=race_evidence(db, entry.race, current),
    )
    db.execute(
        f"INSERT INTO {TABLE} VALUES (?,?,?,?)",
        [
            identifier,
            saved.revision,
            saved.saved_at,
            saved.model_dump_json(),
        ],
    )
    return saved
