"""Race and trial snapshots. The activity link supplies context only."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from metron.performance.reference import Mark
from metron.persistence.schema import Connection

Timing = Literal["chip", "gun", "self_timed", "unknown"]
Distance = Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
Finish = Annotated[int, Field(strict=True, ge=1, le=604_800_000)]


class Fields(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_day: date
    event_name: Annotated[str, Field(min_length=1, max_length=160)]
    kind: Literal["race", "trial"]
    distance_mm: Distance
    finish_ms: Finish
    timing: Timing
    other_official_ms: Finish | None = None
    activity_id: UUID | None = None
    reference: Annotated[str, Field(max_length=500)] | None = None
    conditions: Annotated[str, Field(max_length=2000)] | None = None
    notes: Annotated[str, Field(max_length=4000)] | None = None

    effort: Literal["Maximal", "Hard", "Controlled", "Training effort"] | None = None
    execution: Annotated[int, Field(strict=True, ge=1, le=5)] | None = None
    relevance: Literal["Representative", "Context only", "Unsure"] | None = None
    tags: (
        list[
            Literal[
                "Hot",
                "Cold",
                "Windy",
                "Humid",
                "Wet",
                "Flat",
                "Rolling",
                "Hilly",
                "Technical",
                "Congested",
                "Pacing",
                "Fuelling",
                "Fatigue",
                "Illness",
                "Terrain",
                "Fitness improved since",
                "Untapered",
                "Tune-up race",
                "Interrupted preparation",
            ]
        ]
        | None
    ) = None

    @field_validator("event_name", "reference", "conditions", "notes", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @model_validator(mode="after")
    def official_pair(self):
        if self.other_official_ms is not None and self.timing not in ("chip", "gun"):
            raise ValueError("alternate timing requires chip or gun")
        return self


class Result(Fields):
    result_id: UUID
    revision: int
    saved_at: datetime

    def mark(self) -> Mark:
        return Mark(self.distance_mm / 1000, self.finish_ms / 1000)


class Conflict(Exception):
    def __init__(self, current: Result):
        self.current = current


class InvalidLink(Exception):
    pass


COLUMNS = ", ".join(("result_id", "revision", "saved_at", *Fields.model_fields))
TABLE = "metron.metron.performance_revision"


def read(db: Connection, identifier: UUID | None = None, *, before=None, limit=51):
    filter_sql = "result_id=? AND (? IS NULL OR revision<?)" if identifier else "true"
    latest = (
        ""
        if identifier
        else ("QUALIFY row_number() OVER (PARTITION BY result_id ORDER BY revision DESC)=1")
    )
    ordering = "revision DESC" if identifier else "event_day DESC,result_id"
    rows = db.execute(
        f"""SELECT {COLUMNS} FROM {TABLE} WHERE {filter_sql}
        {latest} ORDER BY {ordering} LIMIT ?""",
        [identifier, before, before, limit] if identifier else [limit],
    ).fetchall()
    return result_rows(rows)


def result_rows(rows):
    names = COLUMNS.split(", ")
    return [Result(**dict(zip(names, row, strict=True))) for row in rows]


def race_history(db: Connection, as_of: date, distances: tuple[int, ...]) -> list[Result]:
    rows = db.execute(
        f"""WITH heads AS (
            SELECT {COLUMNS} FROM {TABLE}
            QUALIFY row_number() OVER (PARTITION BY result_id ORDER BY revision DESC)=1
        )
        SELECT {COLUMNS} FROM heads
        WHERE kind='race' AND timing<>'unknown' AND event_day<=? AND distance_mm=ANY(?)
        ORDER BY event_day DESC,distance_mm DESC,result_id""",
        [as_of, list(distances)],
    ).fetchall()
    return result_rows(rows)


def save(db: Connection, identifier: UUID, expected: int, fields: Fields) -> Result | None:
    head = next(iter(read(db, identifier, limit=1)), None)
    values = fields.model_dump()
    if head:
        if expected <= head.revision and values == head.model_dump(
            include=set(Fields.model_fields)
        ):
            return head
        if head.revision != expected:
            raise Conflict(head)
    elif expected:
        return None
    if (
        fields.activity_id
        and not db.execute(
            "SELECT 1 FROM metron.metron.activity WHERE activity_id=?", [fields.activity_id]
        ).fetchone()
    ):
        raise InvalidLink
    if not head:
        db.execute("INSERT INTO metron.metron.performance_result VALUES (?)", [identifier])
    revision = head.revision + 1 if head else 1
    params = ",".join("?" for _ in values)
    saved = db.execute(
        f"INSERT INTO {TABLE} ({COLUMNS}) VALUES (?,?,now(),{params}) RETURNING saved_at",
        [identifier, revision, *values.values()],
    ).fetchall()[0][0]
    return Result(result_id=identifier, revision=revision, saved_at=saved, **values)


def through(db: Connection, day: date, known_at: datetime | None = None) -> list[Result]:
    # Resolve the revision first. A date correction must not resurrect a stale result.
    rows = db.execute(
        f"""WITH heads AS (
      SELECT {COLUMNS} FROM {TABLE} WHERE ? IS NULL OR saved_at <= ?
      QUALIFY row_number() OVER (PARTITION BY result_id ORDER BY revision DESC)=1
    ) SELECT {COLUMNS} FROM heads WHERE event_day<=? ORDER BY event_day,finish_ms,result_id""",
        [known_at, known_at, day],
    ).fetchall()
    return result_rows(rows)


def dismiss(db: Connection, activity: UUID, dismissed: bool) -> bool:
    return (
        db.execute(
            """INSERT INTO metron.metron.race_discovery
    SELECT activity_id, ? FROM metron.metron.activity WHERE activity_id=?
    ON CONFLICT(activity_id) DO UPDATE SET dismissed=excluded.dismissed
    RETURNING dismissed""",
            [dismissed, activity],
        ).fetchone()
        is not None
    )


def hidden(db: Connection) -> set[UUID]:
    return {
        row[0]
        for row in db.execute(
            "SELECT activity_id FROM metron.metron.race_discovery WHERE dismissed"
        ).fetchall()
    }


def exclusions(db: Connection) -> set[str]:
    return {
        key
        for key, choice in db.execute("""SELECT review_key,choice
        FROM metron.metron.training_insight_review
        QUALIFY row_number() OVER (PARTITION BY review_key ORDER BY revision DESC)=1""").fetchall()
        if choice == "excluded"
    }
