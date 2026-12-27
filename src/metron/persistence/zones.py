"""Approved zone versions. The write owner serialises approval per track."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from metron.domain.intensity import Boundary
from metron.persistence.schema import Connection

Track = Literal["pace", "hr", "marathon"]
TRACKS: tuple[Track, ...] = ("pace", "hr", "marathon")
Value = Annotated[float, Field(gt=0, allow_inf_nan=False, strict=True)]
Band = tuple[Value, Value]
RevisionNumber = Annotated[int, Field(gt=0, strict=True)]
TABLE = "metron.metron.zone_revision"


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    track: Track
    effective_day: date
    supersedes: RevisionNumber | None = None
    source: Literal["manual", "field", "lactate", "race"]
    evidence: Annotated[str, Field(min_length=1, max_length=1000)] | None = None
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    lt1: Value | None = None
    lt2: Value | None = None
    near_lt1: Band | None = None
    near_lt2: Band | None = None
    marathon: Band | None = None

    @model_validator(mode="after")
    def validate_track(self) -> Self:
        for band in (self.near_lt1, self.near_lt2, self.marathon):
            if band is not None and band[0] >= band[1]:
                raise ValueError("invalid_band_order")
        if self.track == "marathon":
            if self.marathon is None or any(
                value is not None for value in (self.lt1, self.lt2, self.near_lt1, self.near_lt2)
            ):
                raise ValueError("marathon_requires_only_pace_band")
            return self
        if self.lt1 is None or self.lt2 is None or self.marathon is not None:
            raise ValueError("zone_requires_two_boundaries")
        if (self.track == "pace" and self.lt1 <= self.lt2) or (
            self.track == "hr" and self.lt1 >= self.lt2
        ):
            raise ValueError("invalid_boundary_order")
        for band, threshold in ((self.near_lt1, self.lt1), (self.near_lt2, self.lt2)):
            if band is not None and not band[0] <= threshold <= band[1]:
                raise ValueError("threshold_outside_band")
        return self


class Version(Proposal):
    revision: RevisionNumber
    approved_at: datetime

    def boundary(self) -> Boundary | None:
        if self.lt1 is None or self.lt2 is None:
            return None
        return Boundary(self.lt1, self.lt2, self.near_lt1, self.near_lt2)


class Conflict(Exception):
    pass


FIELDS = tuple(Proposal.model_fields)
COLUMNS = ", ".join((*FIELDS, "revision", "approved_at"))


def history(db: Connection) -> list[Version]:
    rows = db.execute(f"SELECT {COLUMNS} FROM {TABLE} ORDER BY track,revision DESC").fetchall()
    return [
        Version(**dict(zip((*FIELDS, "revision", "approved_at"), row, strict=True))) for row in rows
    ]


def effective(versions: list[Version], track: Track, on: date | None) -> Version | None:
    if on is None:
        return None
    return max(
        (v for v in versions if v.track == track and v.effective_day <= on),
        key=lambda v: (v.effective_day, v.revision),
        default=None,
    )


def approve(db: Connection, proposal: Proposal, expected: int) -> Version:
    versions = [v for v in history(db) if v.track == proposal.track]
    head = versions[0] if versions else None
    revision = head.revision if head else 0
    values = proposal.model_dump()
    if (
        head
        and expected in (revision - 1, revision)
        and values == head.model_dump(include=set(FIELDS))
    ):
        return head
    prior = next((v for v in versions if v.effective_day == proposal.effective_day), None)
    if expected != revision or proposal.supersedes != (prior.revision if prior else None):
        raise Conflict
    placeholders = ",".join("?" for _ in FIELDS)
    approved = db.execute(
        f"INSERT INTO {TABLE} ({COLUMNS}) VALUES ({placeholders},?,now()) RETURNING approved_at",
        [*values.values(), revision + 1],
    ).fetchall()[0][0]
    return Version(**values, revision=revision + 1, approved_at=approved)
