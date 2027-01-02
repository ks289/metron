# Implementation plan

**Status:** Phase 0 complete and accepted. Phase 1 [offline import](work-items/M-004.1.md) and [Garmin API ingestion](work-items/M-004.2.md#implementation-record) are accepted. The [28-day historical backfill](work-items/M-004.3.md#implementation-record) is accepted. [Historical calibration](work-items/M-004.3b.md#gate-a-results) and the [storage investigation](work-items/M-004.3c.md) are accepted. [Gate B](work-items/M-004.3b.md#gate-b-results) is accepted with 548 API-visible recordings. [Incremental sync](work-items/M-004.4.md#implementation-record) is accepted with 549 selections after two passes. [M-004.5 reconciliation](work-items/M-004.5.md#implementation-record) is accepted. All 549 selected recordings passed the local checks and M-004 is complete. The [activity explorer](work-items/M-005.md#implementation-record) is accepted. [Recording notes, effort and intended purpose](work-items/M-006.md#implementation-record) are accepted. [Weekly and monthly summaries](work-items/M-007.md#implementation-record) are accepted. [Race results and reference equivalency](work-items/M-008.md#implementation-record) are accepted. Phase 2 [pace and heart-rate zones](work-items/M-009.md#implementation-record) are accepted. [Starting-zone evidence, persisted previews and current-zone history](work-items/M-009a.md#current-zone-history-and-navigation-implementation) are accepted. [Logical sessions and main-effort comparison](work-items/M-010.md#implementation-record) is accepted. [External load, TRIMP and perceived exertion](work-items/M-011.md#implementation-record) is accepted. [Training trends and rolling load](work-items/M-012.md#acceptance) is accepted. [Workout structure and purpose suggestions](work-items/M-013.md#acceptance) are accepted. [Workout comparisons, progression and consistency](work-items/M-014.md#acceptance) are accepted. [Long runs and late-run execution](work-items/M-015.md#acceptance) is accepted. [Garmin HR sync, TRIMP backfill and the optional composite experiment](work-items/M-016.md#implementation-record) are accepted. Phase 2 is complete. [M-017](work-items/M-017.md#acceptance) is accepted. [M-018](work-items/M-018.md#acceptance) and [M-018a splits](work-items/M-018a.md) are accepted. [M-019 training across the ladder and marathon conversion](work-items/M-019.md#acceptance) is accepted. [M-020 Gate A forecast validation](work-items/M-020.md#gate-a-implementation-record) is complete. [Gate B baseline tracking](work-items/M-020.md#acceptance) is accepted. Personal forecast release awaits comparable race outcomes. [M-021 physiological assessment records](work-items/M-021.md#acceptance) is accepted. [M-022 aerobic efficiency and durability](work-items/M-022.md#acceptance) is accepted. [M-023 threshold evidence and Paces](work-items/M-023.md#proposed-approach) is in design review. Later sequencing remains proposed. Each phase produces a usable vertical slice and test evidence. Scope is prioritised; phase estimates are intentionally omitted until existing repository and Garmin coverage are inspected.

See the [project tracker](work-items/README.md) for the current board, deliverable records, data load sequence and milestone dependencies. This plan defines phase scope and acceptance criteria.

## Phase 0 — foundation and source spike

[Phase 0 evidence](work-items/README.md#phase-0--foundation-and-source-evidence-complete) covers the easy, strides and treadmill samples. Race, long-run and missing-stream real examples remain future coverage.

**Deliver:** repo skeleton, dev/test workflow, sample exports, archive and database proof of concept.

- Inspect existing repo; confirm stack and Python/dependency compatibility.
- Establish uv project, Ruff and ty, tests/fixtures; React/TS build and basic FastAPI health endpoint.
- Verify authorised Garmin access options/limits and exported data structure; obtain a small consented representative fixture set (easy, intervals, treadmill, race, long run; missing streams).
- Implement minimal raw archive, manifest, migration and rebuildability spike. Decide safe local write/concurrency and backup procedures.

**Exit criteria:** offline development workflow; no secrets/raw athlete data in Git; one verified sample archived byte-for-byte, parsable from disk, with stable identity and testable schema. If API access is unresolved, continue using local exports.

## Phase 1 — ingestion and activity explorer

**Requirements:** DATA-01–05, DATA-09, TRN-01, NFR-01–07.

- Demonstrate a real historical backfill, idempotent replay and recovery. Extend to full accessible running history when ready and authorised. Preserve revisions and handle incremental sync checkpoints and errors.
- Canonical summary, laps and streams; activity list/detail UI, dates and units; manual notes and RPE.
- Basic weekly/monthly summaries and data coverage status.
- Prove non-destructive reprocessing and backup/restore.

**Exit criteria:** repeated import creates no duplicate workouts; modified payload produces a new raw revision not new activity; reprocessing preserves notes; hand-calculated totals reconcile; missing HR/distance errors appear as missing, not zero.

## Phase 2 — training analysis

**Requirements:** TRN-02–12, relevant EVAL-02/03 and DATA-05.

- Athlete-entered effective-dated pace/HR zones and independent distributions; basic zone proposal data model.
- Load metrics (TRIMP candidate validated, RPE, external), 7/28/90-day trends, descriptive monotony/strain and acute:chronic.
- Logical sessions, manual grouping WU/main/CD, manual overrides; recorded lap-based segments then automatic classification and grouping suggestions.
- Similar-session comparisons, endurance/long-run view, training progression, comparison/recovery flags.
- Defer optional composite load until component methods are robust and validated.

**Exit criteria:** grouped sessions show correct separate main and total metrics with unchanged aggregate distance/time; valid-coverage zone percentages reconcile; distinct pace/HR versions work historically; fixture calculations match references; no misleading risk label.

## Phase 3 — performance modelling

**Requirements:** DATA-07, PERF-01–08.

- Record/import race results; official time/distance and contextual annotations.
- Reference curve/equivalency, actual/PB vs current fitness; goal entry, race ladder and Speed Gap with adjacent pace differentials.
- Add confidence and as-of historical comparisons. Add fitness-based ladder with explicit estimate status as evidence allows.
- Review races and track [distance-specific estimates](work-items/M-018.md) using only evidence available at each historical cutoff.
- Evaluate adaptive athlete model against held-out results; retain mathematical reference and separate marathon-specific evidence view rather than premature predictive guarantees.

**Exit criteria:** race results never presented as estimates or vice versa; target-backwards equivalencies and signed gaps match [worked example](analytics-methodology.md#speed-gap-goal-backwards); insufficient evidence represented; no future information in historical view; model validation documented.

Phase 2 and 3 are separable after the ingestion foundation; implement a thin performance ladder earlier if it is useful without blocking training analyses.

## Phase 4 — physiological development and assessment

**Requirements:** DATA-06, PHYS-01–07, EVAL-01–04, PERF-01.

- Standalone and linked assessment records/protocols and lactate stages.
- Comparable steady-run efficiency benchmarks and curve model; threshold estimates with evidence and suggested zone updates; measured versus vendor/independent estimated VO₂.
- Show athlete-specific training paces with source, status and metric/imperial units in the [Paces page](work-items/M-023.md).
- Version evidence/confidence; surface the eight-dimension assessment and progress/balance/goal context.
- Targeted assessment suggestions; support lab measurements and durability assessments with appropriate protocol metadata.
- Validate each physiological model and display uncertainty; no unsupported formula or universal scoring system.

**Exit criteria:** protocol differences and confounders can exclude/qualify observations; a lactate point remains measured while derived threshold is estimated; two correlated metrics do not count as independent confirmation; low-evidence dimensions show unknown/qualified rather than false deficits.

## Phase 5 — blocks and planning

**Requirements:** DATA-08, PLAN-01–03, PLAN-07, PLAN-11, TRN-10, EVAL-03.

- Define blocks, phases, goals and intended adaptations. Record profile, style, preferences and constraints.
- [Save the next goal race](work-items/M-026.md) once and reuse it in Performance, training blocks and weekly load targets.
- Manual plans and versioning, logical-session matching and adherence; propose detected subdivisions and cutbacks; block comparison and effectiveness view.
- Define reusable workout/session schema, calculation and constraint validators. Support plan input without any AI model.
- [Import and track blocks](work-items/M-027.md) alongside manual plans. Verify duplicate imports, revisions and execution across moved and grouped runs.
- Validate [weekly goal targets and daily forecasts](work-items/M-028a.md) against historical weeks. Reconcile forecast totals after completed runs replace planned contributions.

**Exit criteria:** approved version remains separate from actual sessions, manual edits create versions, planned versus completed totals match without duplicate credit, block review distinguishes delivered stimulus from outcomes and supports follow-up.

## Phase 6 — recommendations and collaboration

**Requirements:** PLAN-04–07, remaining EVAL-01–04.

- Curate source-backed principle/workout records; design structured recommendation context and output contracts.
- Generate priorities, rationale and practical proposals; allow athlete refinement in app, show diffs, validation and explicit approval.
- Integrate chosen AI provider only after privacy/consent and structured output validation are established. Keep manual workflow functional without AI.
- Evaluate candidate recommendation examples and subsequent block outcomes. Avoid autonomous planning changes.

**Exit criteria:** recommendation uses supplied evidence only, uncertainty is visible, priorities reflect objective/weakness/opportunity, hard constraints enforced, original proposal and revisions preserved, invalid plans cannot be approved, and every plan change requires explicit athlete confirmation.

## Cross-cutting engineering checks

For each slice: spec and acceptance tests; source fixtures; pure metric tests including units and missingness; persistence/migration integration tests; API schema tests; UI behaviour/empty/error state tests; lint/type/build; measure query performance against real history before optimising. Record actual method choices and research references. Revisit [open questions](open-questions.md) as needed.

## Milestone sequencing

The [roadmap](work-items/README.md#roadmap) extends the original M-001 through
M-010 issue list and preserves their IDs. Use its dependencies to plan work.
Deliver small useful slices before expanding foundations. The initial race
ladder can proceed independently of the full training analysis pipeline.

## Final UI polish

After feature delivery, [M-035](work-items/M-035.md) reviews the built
screens using the athlete’s screenshots and descriptions to guide changes.
