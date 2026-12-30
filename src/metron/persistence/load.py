"""Dated athlete inputs for the training load model."""

from metron.domain.load import Profile, ProfileFields
from metron.persistence.schema import Connection

TABLE = "metron.metron.load_hr_profile"
FIELDS = (*ProfileFields.model_fields, "revision", "saved_at")


class Conflict(Exception):
    pass


def history(db: Connection) -> list[Profile]:
    rows = db.execute(f"""
        SELECT {",".join(FIELDS)}, EXISTS (
            SELECT 1 FROM metron.metron.garmin_hr_observation g WHERE g.revision=p.revision
        ) FROM {TABLE} p ORDER BY revision
    """).fetchall()
    return [Profile(**dict(zip((*FIELDS, "garmin_reference"), row, strict=True))) for row in rows]


def save(db: Connection, fields: ProfileFields, expected: int) -> Profile:
    previous = history(db)
    revision = previous[-1].revision if previous else 0
    if revision != expected:
        raise Conflict
    if previous and fields.model_dump() == previous[-1].model_dump(
        include=set(ProfileFields.model_fields)
    ):
        return previous[-1]
    saved = db.execute(
        f"""INSERT INTO {TABLE}
            (revision,effective_day,resting_bpm,maximum_bpm,coefficients,resting_source,maximum_source,saved_at)
            VALUES (?,?,?,?,?,?,?,now()) RETURNING saved_at""",
        [revision + 1, *fields.model_dump().values()],
    ).fetchall()[0][0]
    return Profile(**fields.model_dump(), revision=revision + 1, saved_at=saved)
