"""Typed, source-labelled observations from completed assessments."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from metron.persistence.performance import Result

type Family = Literal[
    "lactate", "field_threshold", "time_trial", "efficiency", "durability", "vo2max", "economy"
]
type Origin = Literal["athlete_reported", "lab_reported", "garmin_reported", "recording"]
type Text = Annotated[str, Field(min_length=1, max_length=160)]
type Notes = Annotated[str, Field(max_length=4000)]
type PositiveRevision = Annotated[int, Field(strict=True, ge=1)]
VERSION = "assessment-v1"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Metric(Record):
    key: str
    label: str
    units: tuple[str, ...]


METRICS = (
    Metric(key="pace", label="Pace or speed", units=("s/km", "km/h", "min/km")),
    Metric(key="hr", label="Heart rate", units=("bpm",)),
    Metric(key="threshold_pace", label="Reported threshold pace", units=("s/km", "km/h", "min/km")),
    Metric(key="threshold_hr", label="Reported threshold HR", units=("bpm",)),
    Metric(key="lactate", label="Blood lactate", units=("mmol/L",)),
    Metric(key="grade", label="Grade", units=("%",)),
    Metric(key="elapsed", label="Elapsed time", units=("s", "min")),
    Metric(key="active", label="Active time", units=("s", "min")),
    Metric(key="distance", label="Distance", units=("m", "km", "mi")),
    Metric(key="vo2max", label="Reported VO₂max or VO₂peak", units=("mL/kg/min", "L/min")),
    Metric(key="economy", label="Reported running economy", units=("mL/kg/km", "mL/kg/min")),
)
BY_METRIC = {metric.key: metric for metric in METRICS}


class Template(Record):
    family: Family
    label: str
    suggested: tuple[str, ...]


TEMPLATES = (
    Template(
        family="lactate",
        label="Lactate step test",
        suggested=("active", "pace", "hr", "lactate", "grade"),
    ),
    Template(
        family="field_threshold",
        label="Field threshold",
        suggested=("threshold_pace", "threshold_hr", "active"),
    ),
    Template(family="time_trial", label="Time trial", suggested=("distance", "elapsed")),
    Template(family="efficiency", label="Aerobic efficiency", suggested=("pace", "hr", "active")),
    Template(family="durability", label="Durability", suggested=("pace", "hr", "active")),
    Template(family="vo2max", label="Laboratory VO₂max", suggested=("vo2max",)),
    Template(
        family="economy", label="Laboratory running economy", suggested=("economy", "pace", "grade")
    ),
)


class Observation(Record):
    metric: str
    value: float
    unit: str
    source: Origin
    observed_on: date | None = None
    sample_offset_s: float | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def valid_observation(self):
        definition = BY_METRIC.get(self.metric)
        if definition is None or self.unit not in definition.units:
            raise ValueError("assessment_invalid_unit")
        if self.metric != "grade" and self.value <= 0:
            raise ValueError("assessment_positive_measurement")
        # Canonical conversions also need to be finite for unusually small or large inputs.
        if self.metric != "grade" and not 1e-9 <= self.value <= 1e9:
            raise ValueError("assessment_value_out_of_bounds")
        if self.sample_offset_s is not None and self.metric != "lactate":
            raise ValueError("assessment_lactate_timing_only")
        return self


class Bounds(Record):
    start_s: Annotated[float, Field(ge=0)]
    end_s: Annotated[float, Field(gt=0)]

    @model_validator(mode="after")
    def ordered(self):
        if self.end_s <= self.start_s:
            raise ValueError("assessment_segment_order")
        return self


class Stage(Record):
    label: Text
    bounds: Bounds | None = None
    observations: Annotated[list[Observation], Field(max_length=40)] = Field(default_factory=list)


class Link(Record):
    id: UUID
    revision: PositiveRevision


class Fields(Record):
    name: Text
    day: date
    family: Family
    protocol: Text | None = None
    protocol_version: Text | None = None
    conditions: Notes | None = None
    notes: Notes | None = None
    recording: Link | None = None
    race: Link | None = None
    bounds: Bounds | None = None
    observations: Annotated[list[Observation], Field(max_length=40)] = Field(default_factory=list)
    stages: Annotated[list[Stage], Field(max_length=40)] = Field(default_factory=list)

    @model_validator(mode="after")
    def links_and_sources(self):
        previous_end = 0.0
        for stage in self.stages:
            if stage.bounds:
                if stage.bounds.start_s < previous_end:
                    raise ValueError("assessment_stage_overlap")
                if self.bounds and (
                    stage.bounds.start_s < self.bounds.start_s
                    or stage.bounds.end_s > self.bounds.end_s
                ):
                    raise ValueError("assessment_stage_outside_segment")
                previous_end = stage.bounds.end_s
        if not self.recording and (self.bounds or previous_end):
            raise ValueError("assessment_segment_requires_recording")
        if any(
            item.source == "recording"
            for group in (self.observations, *(stage.observations for stage in self.stages))
            for item in group
        ):
            raise ValueError("assessment_recording_source_is_derived")
        return self


class RecordingEvidence(Record):
    title: str
    date: date | None
    processing: UUID
    observations: list[Observation]
    stages: list[list[Observation]]


class Assessment(Fields):
    assessment_id: UUID
    revision: int
    saved_at: datetime
    template_version: str = VERSION
    recording_evidence: RecordingEvidence | None = None
    race_evidence: Result | None = None


class Value(Record):
    value: float
    unit: str
    source: Origin
    original_value: float
    original_unit: str
    observed_on: date | None
    sample_offset_s: float | None
    notes: Notes | None


def normalized(observation: Observation) -> Value:
    value, unit = observation.value, observation.unit
    if unit == "km/h":
        value, unit = 3600 / value, "s/km"
    elif unit == "min/km":
        value, unit = value * 60, "s/km"
    elif unit == "min":
        value, unit = value * 60, "s"
    elif unit == "km":
        value, unit = value * 1000, "m"
    elif unit == "mi":
        value, unit = value * 1609.344, "m"
    return Value(
        value=value,
        unit=unit,
        source=observation.source,
        original_value=observation.value,
        original_unit=observation.unit,
        observed_on=observation.observed_on,
        sample_offset_s=observation.sample_offset_s,
        notes=observation.notes,
    )


class Pair(Record):
    label: str
    first: list[Value]
    second: list[Value]


class Comparison(Record):
    qualifications: list[str]
    rows: list[Pair]


def values(record: Assessment) -> dict[tuple[int, str], list[Value]]:
    evidence = record.recording_evidence
    groups = [record.observations + (evidence.observations if evidence else [])]
    groups.extend(
        stage.observations + (evidence.stages[i] if evidence else [])
        for i, stage in enumerate(record.stages)
    )
    result: dict[tuple[int, str], list[Value]] = {}
    for index, measurements in enumerate(groups):
        for item in measurements:
            result.setdefault((index, item.metric), []).append(normalized(item))
    return result


def compare(first: Assessment, second: Assessment) -> Comparison:
    a, b = values(first), values(second)
    qualifications = []
    if (
        not first.protocol
        or not second.protocol
        or not first.protocol_version
        or not second.protocol_version
    ):
        qualifications.append("Protocol details or version are incomplete.")
    if (first.family, first.protocol, first.protocol_version, first.template_version) != (
        second.family,
        second.protocol,
        second.protocol_version,
        second.template_version,
    ):
        qualifications.append("Protocol or version differs.")
    if not first.conditions or not second.conditions:
        qualifications.append("Conditions are incomplete.")
    elif first.conditions != second.conditions:
        qualifications.append("Recorded conditions differ.")
    if [stage.label for stage in first.stages] != [stage.label for stage in second.stages]:
        qualifications.append("Stage labels or stage count differ. Rows align by position.")
    if a.keys() != b.keys():
        qualifications.append("Measurement coverage differs.")
    if any(
        {(v.unit, v.source, v.sample_offset_s) for v in a[key]}
        != {(v.unit, v.source, v.sample_offset_s) for v in b[key]}
        for key in a.keys() & b.keys()
    ):
        qualifications.append(
            "Measurement units, sources or sample timing differ after conversion."
        )
    return Comparison(
        qualifications=qualifications,
        rows=[
            Pair(
                label=f"{f'Stage {position} · ' if position else ''}{BY_METRIC[metric].label}",
                first=a.get((position, metric), []),
                second=b.get((position, metric), []),
            )
            for position, metric in sorted(a.keys() | b.keys())
        ],
    )
