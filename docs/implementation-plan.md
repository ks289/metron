# Implementation plan

**Status:** Proposed sequencing. Each phase produces a usable vertical slice and test evidence. Scope is prioritised; phase estimates are intentionally omitted until existing repository and Garmin coverage are inspected.

## Phase 0 — foundation and source spike

**Deliver:** repo skeleton, dev/test workflow, sample exports, archive and database proof of concept.

- Inspect existing repo; confirm stack and Python/dependency compatibility.
- Establish uv project, Ruff and ty, tests/fixtures; React/TS build and basic FastAPI health endpoint.
- Verify authorised Garmin access options/limits and exported data structure; obtain a small consented representative fixture set (easy, intervals, treadmill, race, long run; missing streams).
- Implement minimal raw archive, manifest, migration and rebuildability spike. Decide safe local write/concurrency and backup procedures.

**Exit criteria:** offline development workflow; no secrets/raw athlete data in Git; one verified sample archived byte-for-byte, parsable from disk, with stable identity and testable schema. If API access is unresolved, continue using local exports.

## Phase 1 — ingestion and activity explorer

**Requirements:** DATA-01–05, DATA-09, TRN-01, NFR-01–07.

- Idempotent historical import/replay and incremental sync checkpoint/error handling; preserve revisions.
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
- Evaluate adaptive athlete model against held-out results; retain mathematical reference and separate marathon-specific evidence view rather than premature predictive guarantees.

**Exit criteria:** race results never presented as estimates or vice versa; target-backwards equivalencies and signed gaps match [worked example](analytics-methodology.md#speed-gap-goal-backwards); insufficient evidence represented; no future information in historical view; model validation documented.

Phase 2 and 3 are separable after the ingestion foundation; implement a thin performance ladder earlier if it is useful without blocking training analyses.

## Phase 4 — physiological development and assessment

**Requirements:** DATA-06, PHYS-01–07, EVAL-01–04, PERF-01.

- Standalone and linked assessment records/protocols and lactate stages.
- Comparable steady-run efficiency benchmarks and curve model; threshold estimates with evidence and suggested zone updates; measured versus vendor/independent estimated VO₂.
- Version evidence/confidence; surface the eight-dimension assessment and progress/balance/goal context.
- Targeted assessment suggestions; support lab measurements and durability assessments with appropriate protocol metadata.
- Validate each physiological model and display uncertainty; no unsupported formula or universal scoring system.

**Exit criteria:** protocol differences and confounders can exclude/qualify observations; a lactate point remains measured while derived threshold is estimated; two correlated metrics do not count as independent confirmation; low-evidence dimensions show unknown/qualified rather than false deficits.

## Phase 5 — blocks and planning

**Requirements:** DATA-08, PLAN-01–03, PLAN-07, TRN-10, EVAL-03.

- Block/phase definition, goals and intended adaptations; profile/style/preferences/constraints entry.
- Manual plans and versioning, logical-session matching and adherence; propose detected subdivisions and cutbacks; block comparison and effectiveness view.
- Define reusable workout/session schema, calculation and constraint validators. Support plan input without any AI model.
- External plan imports remain extensible, not a release dependency.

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

## Initial issue list

| Work item | Dependency |
|---|---|
| M-001 Inspect repo, confirm dependency and tooling compatibility | None |
| M-002 Verify Garmin access and representative export shape | None |
| M-003 Create archive manifest + versioned schema + fixtures | M-001/002 |
| M-004 Implement offline import, stable IDs and safe replay | M-003 |
| M-005 Activity summary/detail API + UI | M-004 |
| M-006 Add annotations/RPE and test backup preservation | M-004 |
| M-007 Implement weekly volume and coverage | M-005 |
| M-008 Record races and compute baseline equivalencies + goal gap | M-005 |
| M-009 Version zones and compute distributions | M-004/006 |
| M-010 Logical session grouping/segment corrections | M-005/006 |

Order does not require building broad foundations before any useful feature. Complete first slice before expanding implementation scope.
