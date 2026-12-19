# Canonical data model

**Status:** Logical schema. Table/column names and physical types are proposed. Keep one DuckDB file and a raw archive. Use migrations and actual Garmin samples to finalise DDL.

## Relationships

```mermaid
erDiagram
    ATHLETE ||--o{ ACTIVITY : records
    RAW_OBJECT ||--o{ SOURCE_REVISION : contains
    ACTIVITY ||--o{ SOURCE_REVISION : sourced_from
    ACTIVITY ||--o{ ACTIVITY_SAMPLE : contains
    ACTIVITY ||--o{ LAP : contains
    ATHLETE ||--o{ TRAINING_SESSION : completes
    TRAINING_SESSION ||--o{ SESSION_ACTIVITY : groups
    ACTIVITY ||--o| SESSION_ACTIVITY : assigned_to
    TRAINING_SESSION ||--o{ SESSION_SEGMENT : contains
    ACTIVITY ||--o{ SESSION_SEGMENT : anchors
    ATHLETE ||--o{ TRAINING_BLOCK : defines
    TRAINING_BLOCK ||--o{ BLOCK_PHASE : contains
    ATHLETE ||--o{ ASSESSMENT : performs
    ASSESSMENT ||--o{ ASSESSMENT_STAGE : contains
    ATHLETE ||--o{ RACE_RESULT : achieves
    ATHLETE ||--o{ ZONE_VERSION : approves
    ATHLETE ||--o{ OBSERVATION : records
    TRAINING_BLOCK ||--o{ PLAN_VERSION : plans
    PLAN_VERSION ||--o{ PLANNED_SESSION : prescribes
    TRAINING_SESSION ||--o{ PLAN_MATCH : matches
    PLANNED_SESSION ||--o{ PLAN_MATCH : fulfilled_by
    TRAINING_BLOCK ||--o{ RECOMMENDATION : considers
```

Actual links and optionality are described below; assessment, observation and race records may link to activities/sessions independently, not requiring a recorded run.

## Imported records and ingestion

| Entity | Essential fields / relationship |
|---|---|
| raw_object | ID, provider, relative path, content hash, format, byte size, archived_at; immutable |
| ingestion_run | ID, provider, started/finished_at, method, requested range/cursor, status, counts, structured errors |
| source_revision | ID, provider, external activity ID, raw_object ID, import run ID, observed_at, parser version; links stable canonical activity, multiple raw artifacts may be grouped under a provider revision identifier |
| activity | Internal ID, athlete ID, sport, source start/end, elapsed/moving/timer duration, distance, elevation, summary HR/speed/cadence, treadmill/indoor flag, provider context, current source/version; no manually overwritten raw fields |
| activity_sample | Activity ID, sample index and timestamp/relative elapsed time; cumulative distance, position/elevation, speed, HR, cadence, power, dynamics, temperature as available; provenance and quality flags |
| lap | Activity ID, source lap identifier/order, start/end or sample bounds, timing/distance and available summaries; preserve source lap structure |
| import_issue | Object/run ID, stage, issue code, severity, affected field/range, message and resolution |

An activity may be revised or linked to multiple source objects, but its internal ID remains stable. One provider/activity identity maps to at most one canonical activity. A source content change is not a second workout. Explicitly distinguish deleted, unavailable, failed and imported activities; deletion policy should not erase local annotations automatically.

## Logical sessions and segments

| Entity | Essential fields / relationship |
|---|---|
| training_session | ID, athlete ID, ordered activity association(s), derived start/end, detected classification/purpose, algorithm version, manual classification, long-run flags, validation status |
| session_activity | Session ID, activity ID, order, optional role (WU/main/CD), grouping provenance/status |
| session_segment | Session ID, anchor activity ID, source time/sample start/end, type, detected/manual status, method/version, optional logical interval group |
| session_override | Target session/segment, edited fields, previous/proposed value, reason, recorded_at; retain correction history |

Conventions:
- An ordinary recording is a one-activity logical session. A treadmill workout may be multiple recordings, including an outdoor commute as WU/CD.
- No recording belongs to more than one accepted logical session at once. Grouping suggestions do not change totals until accepted; auto grouping policy in implementation requires review.
- Segment anchors remain within their source activity. Session sequence preserves time gaps; report elapsed span separately from summed active time. Do not invent samples across gaps.
- A collection of intervals across activities can be analysed as one session. No overlap in accounting for a given segmentation scheme; tags may overlap.
- Corrections are layered on derived interpretation, never on raw source facts. Reprocessing should surface conflicting anchors for review.
- Volume/load totals aggregate canonical activity contributions once. Session count and intended-purpose summaries use logical sessions. Manual grouping does not make actual run time longer or shorter.

## Athlete-owned records

| Entity | Essential fields / relationship |
|---|---|
| athlete | Internal ID, timezone, units, profile and optional demographics relevant to validated models; personal-use single athlete initially |
| athlete_profile_version | Athlete ID, effective interval, training experience and physiological inputs (e.g. max/rest HR when supplied), source/confidence; no wellness feed required |
| preference_version | Athlete ID, effective time, preferred coaching principles, weekly scheduling, session/style preferences, usual/max volume, strength commitments, treadmill/terrain availability, hard constraints vs soft preferences |
| observation | ID, athlete ID, observed_at, recorded_at, optional activity/session/date/block/assessment reference, type, text/value/unit/scale, context and revision |
| assessment_protocol | ID/version, type, template or custom, stage definitions, input requirements and notes |
| assessment | ID, athlete ID, protocol version, performed_at, conditions, optional activity/session link, result summary, provenance and quality |
| assessment_stage | Assessment ID, stage order, target and actual speed/pace, duration, HR, lactate (mmol/L), optional RPE and sample timing/notes; nullable values |
| physiological_measurement | Assessment/stage reference, quantity, value, unit, method, device/source, observed_at, quality; supports lab VO₂/economy and other measured outputs |
| race_result | ID, athlete ID, event/date, official distance and time, time type, race/time trial, course/weather/execution notes, optional source activity/session ID, verified/manual status |
| goal | Athlete ID, event/date/distance, target time or adaptation objective, importance, status, version |

Store athlete inputs as editable/retained revisions where historical context matters. Notes need no vector database; text and typed contextual fields in DuckDB are sufficient. Free-form context is not a substitute for structured preferences and objective/measurement fields.

## Periods, plans and collaboration

| Entity | Essential fields / relationship |
|---|---|
| training_block | ID, athlete ID, start/end date, name, linked goal(s), intended adaptations/maintenance goals, evaluation windows, status, definition origin (athlete or suggested) |
| block_phase | Block ID, date range, objective, planned emphasis, definition/version |
| plan_version | ID, block ID, parent/version, proposal reference, athlete/preferences/zone snapshot references, status (draft/approved/superseded), timestamp |
| planned_session | Plan version ID, session date/local timezone, priority, intended purpose, structure, segments, estimated duration/distance, target pace/HR or relative intensity, substitutions/constraints |
| plan_match | Planned session ID + actual logical session ID, matching method, status (suggested/confirmed), variance or split/join explanation |
| recommendation | ID, block/goal/assessment context, method/model/knowledge version, prioritisation rationale, evidence references, assumptions, proposed stimulus, uncertainty, created_at |
| collaboration_revision | Proposal or plan ID, parent, athlete feedback, structured changes, validation results, rationale, status |
| block_evaluation | Block and plan version reference, evaluation window/as_of, intended vs actual outcomes, evidence, maintenance checks, confidence and unresolved uncertainties |

One active approved plan version per relevant planning scope; approval is explicit and atomic. Historical planned sessions do not become actual sessions. Match one or more recordings via logical session associations with an explicit matching rule to avoid duplicate adherence credit. Plans may be imported later without changing actual activities. Record training interruptions/cutbacks via observations or phase records, with detected and manual status separate.

## Zones, models and calculated evidence

| Entity | Essential fields / relationship |
|---|---|
| zone_version | Athlete, approved effective-from/to, model family, LT1/LT2 pace/speed and HR boundaries independently nullable, source evidence, proposed/approved status and method parameters |
| performance_model_version | Athlete, fit_as_of, model family/parameters, reference/athlete-specific status, accepted/rejected evidence IDs, distance range, confidence/fit diagnostics |
| metric_definition | Stable metric ID, calculation version, units, scope, required inputs, exclusions, direction, interpretation and method reference |
| metric_result | Metric definition/version, athlete/scope, value or unavailable reason, date window/as_of, relevant zone/model/config version, evidence/source revision references, confidence factors and quality flags |
| dimension_assessment | Dimension, athlete/window, trend, relative balance, goal relevance, limitations/hypotheses, evidence IDs, confidence and uncertainty |
| knowledge_record | Principle/workout/method, scope/applicability, structured description, references, source quality, version, contraindications/trade-offs or uncertainty |
| knowledge_reference | Source citation/URL or identifier, publication/date when known, expertise/source type, verification status, summary; not copied proprietary plans |

Metric results may be computed on demand or persisted as selected snapshots. Evidence type is attached to each metric/observation; inference outputs reference the underlying observations, not just a score. Store inputs/config as versioned references sufficient to reproduce important historical outputs. A data revision invalidates affected caches, but does not rewrite an approved historical plan.

## Units, timing and nullability

- Distances in metres; duration/time in seconds; speed in m/s; pace in seconds/km derived only for positive speed; HR in bpm; elevation in metres; lactate in mmol/L; VO₂ with explicit units and absolute vs mass-relative form.
- Preserve original units where useful for audit; normalise at the boundary. Use explicit semantics for cadence, signed/unsigned power, timer vs moving vs elapsed time and temperature.
- Save event timestamps in UTC with original offset/athlete timezone when known. Calendar summaries use athlete-local dates; specify week start (proposed Monday) and inclusive/exclusive intervals.
- Explicit `null` for absent HR, invalid GPS, unknowable RPE, missing zones etc.; separate missingness/quality reason. Never coerce absent data to zero.
- Unrounded values drive calculations. Official race distance/time takes precedence for race modelling when supplied; recorded GPS distance remains separate.
- Every source-derived record includes enough provenance to rerun its parsing. Every manual record includes edit provenance. Important calculations include method/config versions and input revision pointers.
