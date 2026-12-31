# Design decision register

Baseline compiled 2026-12-19.

**Status key:** Agreed = explicitly selected/confirmed in design conversations; Default = delegated judgement or previously recommended choice, reviewable during coding; Provisional = implementation detail proposed here, not user-approved final methodology. No decision implies that a capability is already implemented.

## Product and architecture

| ID | Status | Decision |
|---|---|---|
| D-001 | Agreed | Personal local-first running performance analytics, primarily next-block development and retrospective evaluation, not day-to-day coaching. |
| D-002 | Agreed | Garmin only initially; retain all raw imported in-scope data; no initial wellness/recovery ingestion. The [Personal API pilot](work-items/M-004.2.md) shares the offline archive. Scope Garmin IDs to one confirmed owner and preserve Connect observations separately from FIT results. |
| D-003 | Agreed | Content-addressed raw archive by SHA-256 ([M-003.2](work-items/M-003.2.md)) + DuckDB; drop SQLite/Parquet as separate storage layers initially. Polars for transformations where helpful. |
| D-004 | Agreed | Stable provider-independent IDs, immutable sources, replayable processing and preservation of manual records. Select the first valid summary automatically. Require [explicit approval](work-items/M-003.5.md) to change the selected interpretation and retain prior decisions. [Offline imports](work-items/M-004.1.md) require explicit identity confirmation for unmatched FITs after the first recording. Directory traversal is opt-in, with recursion separately requested. |
| D-005 | Agreed | Manual annotations, lactate and athlete context as first-class records. |
| D-006 | Agreed | Full-stack Python/FastAPI + React/TypeScript; uv, Ruff, ty, preferred Python 3.15 subject to compatibility. Streamlit useful for prototyping, not required in production. |
| D-007 | Agreed | One local write owner, offline-first operation and [explicit offline schema migrations](work-items/M-003.3.md). Validate on startup. Register verified archive objects transactionally and audit offline without automatic repair. Keep analytical methods versioned. Use [independent offline snapshots](work-items/M-003.6.md) of the database and raw archive, restoring only to a new root. Persist [backfill checkpoints and append-only status events](work-items/M-004.3.md#implementation-record) in DuckDB. Support unified history across offline, API and backfill operations. Separate bounded [Gate A calibration](work-items/M-004.3b.md#gate-a-results) from authorisation of the full historical load. [Gate B](work-items/M-004.3b.md#gate-b-implementation) uses two active windows, one in-flight request and a shared request ledger. Keep native DuckDB tables and independent backups following the [storage study](work-items/M-004.3c.md). Use [explicit incremental sync](work-items/M-004.4.md) with seven completed days of overlap, provisional today, fresh detail and original reads, separate discovery and resource status, explicit revision approval and no inferred deletions. [Reconciliation](work-items/M-004.5.md) is read-only with optional independent FIT decoding and a separately reported optional Connect comparison. [Recording annotations](work-items/M-006.md#implementation-record) keep local note continuations and effort overrides as append-only revisions attached to the stable activity ID. |
| D-008 | Agreed | Hybrid block definition: athlete sets objectives/periods, system analyses and proposes subdivisions. |
| D-009 | Agreed | Structured coaching principles, athlete training-style inputs and constraints as data for agent context, not verbatim coaching plans or rigid philosophy templates. |

## Analytics and modelling

| ID | Status | Decision |
|---|---|---|
| D-010 | Agreed | Eight dimensions: aerobic capacity, aerobic efficiency, threshold, speed/aerobic power, endurance, durability, running economy, marathon-specific fitness. All selected metrics retained. |
| D-011 | Agreed | Assess personal progression, performance balance and goal relevance together; no initial external population benchmarks. |
| D-012 | Agreed | Evidence categories measured/observed/estimated/inferred; per-metric confidence uses quality/completeness, recency, repeatability, agreement of independent metrics and confounders. |
| D-013 | Agreed | Short 2–6 weeks, medium 6–16 weeks, long 6–24 months+, rolling windows + blocks and full record accessible. |
| D-014 | Agreed | The first Riegel reference fixes the exponent at 1.06 with an athlete-selected actual anchor. Progress to athlete-specific models as data permits. Support race- and fitness-based ladders while keeping actuals and PBs distinct from estimated fitness. [M-018 Gate B](work-items/M-018.md#gate-b) shows dated references and direct comparisons while workout-adjusted predictions await validation. |
| D-015 | Agreed | Speed Gap: target-backwards shorter-distance equivalents, adjacent pace differentials, actual gaps vs target gaps. Distinguish equivalence, prediction and goal. |
| D-016 | Agreed | Record conditions and adjust only where reliable; otherwise qualify/exclude. Marathon-specific conversion assessed separately. |
| D-017 | Default | Keep a reference curve independent of fitted prediction to make potential weak links visible. Exact exponent and fitting rules are provisional. |
| D-018 | Agreed | All training analysis areas: volume, intensity, load, sessions, progression and long-run analysis; both external and internal load, individual zones. |
| D-019 | Agreed | Separate load metrics plus optional composite, TRIMP and session RPE × duration, 7/28/90-day rolling summaries (90 days was the other selected option). [M-011](work-items/M-011.md) applies the workout rating to the whole timer duration of grouped treadmill workouts, attributing each contribution to its source recording day. Achieved load is visible in weekly and monthly doughnuts. [M-012](work-items/M-012.md) uses an overlapping 7:28 comparison of daily means across complete days. Acute:chronic remains descriptive. [M-016](work-items/M-016.md#implementation-record) adds opt-in Garmin HR settings for fixed-reference TRIMP, with an explicit coefficient choice and dated manual overrides. The athlete selected Banister male. The [accepted experiment](work-items/M-016.md#acceptance) keeps the composite offline and preserves separate RPE and TRIMP displays. |
| D-020 | Agreed | Three physiological domains using LT1/LT2; separate pace/HR classification; lactate, field, race evidence; system proposes zone changes for athlete approval. |
| D-021 | Agreed | Auto classification + manual correction, all session components, intended vs detected stimulus, compare structure and response. Give comparable indoor and outdoor sessions equal base weight. Allow reversible athlete-reported indoor work paces separately from planned pace, recorded splits and calibrated totals (TRN-17). |
| D-022 | Agreed | [Logical sessions](work-items/M-010.md#implementation-record) automatically display clear treadmill triples and support versioned athlete edits and ungrouping. Source recordings remain independent. A treadmill group uses the whole treadmill recording’s RPE, with local override precedence. Other recording ratings retain their original scope and load is a separate decision. |
| D-023 | Agreed | Block comparisons across all eight selected categories, recovery/cutback detection with manual correction, manual and imported blocks in Phase 5, planned versus completed execution and intended adaptation. Progression flags cover volume, intensity, spacing and consistency. |
| D-024 | Agreed | Long-run identification hybrid; all seven classifications non-exclusive; all five fatigue-resistance metrics; progression of distance/duration and quality, all/similar comparisons, general/goal-relative effectiveness. |
| D-025 | Agreed | Hybrid threshold estimation; fixed HR bands + continuous efficiency curves; separate Garmin/independent VO₂ estimates; adjust/filter or qualify context; rolling trends + milestones; qualified estimates or missing evidence. |
| D-026 | Default | Physiological assessments: all seven proposed types, standard and custom protocols, standalone and activity-linked recording, targeted suggestions/adaptive frequency, same-protocol and qualified cross-protocol comparisons. User delegated final judgement. |

## Recommendations and collaboration

| ID | Status | Decision |
|---|---|---|
| D-027 | Agreed | Advisory recommendations initially; priority combines weakness, goal relevance and improvement opportunity. Outputs strategic priorities plus practical sessions/adjustments. Evaluate adaptation at block level. |
| D-028 | Agreed | Collaborative refinement is important: athlete can question, edit, refine and approve in-app; no autonomous daily changes. |
| D-029 | Default | Keep original recommendation, feedback, revision history and approved plan separate from actual training. Validate proposals deterministically. |
| D-030 | Default | No misleading overall fitness score, injury prediction, or automated diagnosis. Maintain evidence and uncertainty; analysis is not autonomous coaching. |
| D-031 | Provisional | Structured knowledge base and model-agnostic AI interfaces in one backend/DuckDB, provider selection and source corpus deferred. |
| D-032 | Provisional | Named releases, package tree, entity columns/API endpoints, baseline constants, scoring, exact classification thresholds and algorithms to validate and refine during coding. |

The athlete approved [one-command startup](work-items/M-001.5.md).
It composes a backed-up offline migration when needed, an incremental
sync with a configured key, and the existing server supervisor.
The server processes themselves continue to validate storage at launch.

## Updating this register

When an implementation finding challenges a decision, record a dated amendment with alternatives, evidence, rationale, consequences and affected requirements. Preserve prior context. Do not turn provisional analytical methods into agreed decisions by implication.
