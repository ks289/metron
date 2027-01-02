# Metron project tracker

**Phase 4 design review · [M-017 complete](M-017.md#acceptance) · [M-018](M-018.md#evidence-history) and [M-018a](M-018a.md) complete · [M-019 complete](M-019.md#acceptance) · [M-020 Gate A complete](M-020.md#gate-a-implementation-record) · [Baseline tracking accepted](M-020.md#acceptance) · [M-021 complete](M-021.md#acceptance) · [M-022 complete](M-022.md#acceptance) · [M-023 design review](M-023.md#proposed-approach)**

**Phase 2 accepted · [M-012 complete](M-012.md#acceptance) · [M-013 complete](M-013.md#acceptance) · [M-014 complete](M-014.md#acceptance) · [M-015 complete](M-015.md#acceptance) · [M-016 complete](M-016.md#acceptance)**

Phase 0 and M-004.1–3 are accepted. Gate A and M-004.3c accepted. Gate B accepted with 548 recordings. M-004.4 and M-004.5 accepted with 549 selections. The independent inventory comparison remains unchecked.

[Board](#board) · [Records](#deliverable-register) · [Data loads](#data-loads) · [Roadmap](#roadmap) · [Review gates](#review-gates)

## Board

| Stage | Work |
|---|---|
| Backlog | Later work is in the roadmap below. |
| Design review | [M-023 Threshold evidence and Paces](M-023.md#proposed-approach) |
| Ready | — |
| In progress | — |
| Blocked | [M-020 Gate B forecast release](M-020.md#gate-b-release-decision) awaits comparable race outcomes |
| Implementation review | [Race terminology](race-terminology.md) · [M-001.5 One-command local startup](M-001.5.md#implementation-record) |
| Complete | M-001.1–4, M-002 preparation and sample review, M-002.1–3, M-003.1–6, M-004.1–3, M-004.3b Gates A and B, M-004.3c, M-004.4–5, M-004, M-005–9, M-009a, M-010, M-011, [M-012](M-012.md#acceptance), [M-013](M-013.md#acceptance), [M-014](M-014.md#acceptance), [M-015](M-015.md#acceptance), [M-016](M-016.md#acceptance), [M-017](M-017.md#acceptance), [M-018](M-018.md#acceptance), [M-018a](M-018a.md) · [Chart axes](chart-axes.md) · [M-019](M-019.md#acceptance) · [M-020 Gate A and baseline tracking](M-020.md#acceptance) · [M-021](M-021.md#acceptance) · [M-022](M-022.md#acceptance) |

### Open decisions and blockers

- **Q-06 follow-up** — [Sample verification](M-002.3.md#pre-m-003-verification--source-agreement) supports session cadence. FIT effort encoding is verified. [M-011](M-011.md) implemented duration and grouped load accounting. [M-016](M-016.md#implementation-record) supplies a fixed Garmin HR reference for TRIMP. [M-012](M-012.md) covers monotony, strain and rolling coverage.
- **M-004.3b** — Repeat the recovery drill when production corrections and plans exist.
- **Garmin coverage follow-up** — Q-01 and Q-05 remain open for independent inventory evidence, multisport, late uploads, edits and deletions.

See [open questions](../open-questions.md) for unresolved choices and
[decisions](../decisions.md) for confirmed ones.

## Deliverable register

Each link leads to the design, implementation evidence and review history.
Use the board for current work and the register for individual outcomes.

| Deliverable | Scope | Status |
|---|---|---|
| [M-001.1](M-001.1.md) | Compatibility and dependency choices | Complete |
| [M-001.2](M-001.2.md) | Development workflow, privacy and CI | Complete |
| [M-001.3](M-001.3.md) | Local API and browser connection | Complete |
| [M-001.4](M-001.4.md) | Development launcher, testing and UI conventions | Complete |
| [M-001.5](M-001.5.md) | One-command migration, incremental sync and app startup | Implementation review |
| [M-002 preparation](M-002-preparation.md) | Garmin export collection skill and [sample review](M-002-sample-review.md) | Complete |
| [M-002.1](M-002.1.md) | Personal API documentation and integration design | Complete |
| [M-002.2](M-002.2.md) | Three-activity authenticated comparison | Complete |
| [M-002.3](M-002.3.md) | Source mapping and canonical contracts | Complete |
| [M-003.1](M-003.1.md) | Storage architecture and database lifecycle | Complete |
| [M-003.2](M-003.2.md) | Immutable raw archive installation | Complete |
| [M-003.3](M-003.3.md) | Versioned schema, migrations and archive manifest | Complete |
| [M-003.4](M-003.4.md) | First archived FIT summary and stable recording identity | Complete |
| [M-003.5](M-003.5.md) | Replay, deduplication and revision handling | Complete |
| [M-003.6](M-003.6.md) | Backup, isolated restore and recovery drill | Complete |
| [M-004.1](M-004.1.md) | Offline file and directory import, laps, streams and quality | Complete |
| [M-004.2](M-004.2.md) | Bounded Garmin Personal API import and offline reconciliation | Complete |
| [M-004.3](M-004.3.md) | Real historical backfill, resumable windows and readiness for full history | Complete |
| [M-004.3b](M-004.3b.md) | Full accessible running history and coordinated batches | Complete · Gates A and B accepted |
| [M-004.3c](M-004.3c.md) | Storage efficiency investigation | Complete |
| [M-004.4](M-004.4.md) | Incremental Garmin sync | Complete |
| [M-004.5](M-004.5.md) | Ingestion reconciliation and coverage | Complete |
| [M-004](#data-loads) | Historical and incremental ingestion | Complete |
| [M-005](M-005.md) | Browse and inspect selected recordings | Complete |
| [M-006](M-006.md) | Recording notes, effort and intended purpose | Complete |
| [M-007](M-007.md) | Weekly and monthly summaries | Complete |
| [M-008](M-008.md#implementation-record) | Race results and reference equivalency | Complete |
| [M-009](M-009.md#implementation-record) | Effective-dated pace and heart-rate zones and intensity exposure | Complete |
| [M-009a](M-009a.md#implementation-record) | Review starting-zone evidence, provisional zones and current-zone history | Complete |
| [M-010](M-010.md) | Group recordings, correct segments and compare main effort with whole session | Complete |
| [M-011](M-011.md) | External load, HR-based TRIMP and RPE load with separate coverage | Complete |
| [M-012](M-012.md#acceptance) | Training charts, rolling load and descriptive comparisons | Complete |
| [M-013](M-013.md#implementation-record) | Workout structure and purpose suggestions on import. Approved historical suggestions published and verified in Activities | Complete |
| [M-014](M-014.md#implementation-record) | Compare similar workouts and surface progression and consistency | Complete |
| [M-015](M-015.md#acceptance) | Identify and compare long runs and late-run execution | Complete |
| [M-016](M-016.md#acceptance) | Garmin HR sync, TRIMP backfill and composite experiment | Complete |
| [M-017](M-017.md#acceptance) | Race reviews, PB history and race-based Speed Ladder | Complete |
| [M-018](M-018.md#gate-b) | Current race shape, fitness ladder and goal gaps | Complete |
| [M-018a](M-018a.md) | Splits and running-only time | Complete |
| [Race terminology](race-terminology.md) | Consistent goal labels in Performance | Implementation review |
| [Chart axes](chart-axes.md) | Cross-app chart labels, units and ticks | Complete |
| [M-019](M-019.md) | Training across the ladder and marathon conversion | Complete |
| [M-020](M-020.md) | Validate individualised race forecasts | Gate A and baseline tracking accepted · Personal forecast release deferred |
| [M-021](M-021.md) | Physiological assessment records | Complete |
| [M-022](M-022.md#acceptance) | Aerobic efficiency and durability | Complete |
| [M-023](M-023.md#proposed-approach) | Threshold evidence, zone revision review and Paces | Design review |
| [M-035](M-035.md) | Athlete-guided UI polish and calculation popovers across existing screens | Backlog |

## Data loads

**First real sample — M-003.4. First real historical backfill — M-004.3.**
The earlier three-activity experiment compared sources. It did not populate
the application database. M-004.1 loaded three exports in a temporary private store. M-004.2 imported three recordings into a separate private development store and verified offline replay. M-004.3 loaded 25 recordings across 28 days into the personal store. Five windows verified. M-004.3b Gate A replayed nine recordings in isolation and matched all 25 personal search rows. Gate B verified 548 distinct API-visible recordings in 692 days. M-004.4 added one recording. The repeat preserved all 549 selections. Both syncs replayed offline. M-004.5 reconciled a restored copy without a new import.

| M-004 step | Data and outcome | Depends on |
|---|---|---|
| [M-004.1 Offline import](M-004.1.md) | Real exports through a repeatable importer with IDs, summaries, laps, streams, dynamics and missingness | M-003 |
| [M-004.2 API ingestion](M-004.2.md) | Small recent window. Match API and offline evidence and preserve distinct revisions | M-004.1, M-002.2 |
| [M-004.3 Historical backfill](M-004.3.md) | 28 days verified in the personal store. Full range covered by Gate B | M-004.2 |
| [M-004.3b Full history](M-004.3b.md) | Gate B verified 523 new recordings and reused 25. Two verified checkpoints | M-004.3 |
| [M-004.3c Storage study](M-004.3c.md) | Offline trials only. Revised 4.0 GB reserve accepted | M-004.3b Gate A |
| [M-004.4 Incremental sync](M-004.4.md) | Two eight-day passes. One new recording and nine duplicate observations. No unresolved items | M-004.3b |
| [M-004.5 Reconciliation](M-004.5.md) | Standard and deep checks passed for all 549 selections and the five-recording overlap. Separate Connect inventory unchecked | M-004.4 |

The [authenticated startup verification](M-001.5.md#authenticated-startup-verification--28-december-2026) added three recordings on 28 December 2026. The live explorer returned 552 distinct activities.

## Roadmap

IDs are stable references. Dependencies determine order. M-008 can start
alongside training analysis once M-005 is available. Later IDs and splits
are planning proposals. Each analysis includes its calculation, evidence,
validation and user-facing result where applicable. Method choices remain
open until their design reviews.

The [implementation plan](../implementation-plan.md) defines phase scope and
full exit criteria. The checkboxes below track acceptance. Apply
[requirements](../requirements.md) NFR-01–08 throughout.

### Phase 0 — Foundation and source evidence (complete)

| ID | Outcome | Depends on |
|---|---|---|
| M-001 | Local development, tooling, tests and browser connection | — |
| M-002 | Garmin access, sample evidence and source contracts | — |
| M-003 | Immutable archive, versioned database, sample summary, replay and recovery | M-001, M-002 evidence |

- [x] Establish [offline development and test workflow](M-001.2.md).
- [x] Reopen a byte-identical real sample, parse it offline and demonstrate [stable identity and schema](M-003.4.md#private-easy-run-check).
- [x] Demonstrate [changed-input replay and explicit approval](M-003.5.md#implementation-record).
- [x] Accept the [M-003.6 restore evidence](M-003.6.md#implementation-record) for athlete-owned fixture data.

### Phase 1 — Ingestion and activity explorer

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| M-004 | [Historical and incremental ingestion](#data-loads) | M-003 | DATA-01–04, DATA-09 |
| [M-005](M-005.md) | Browse activities, inspect summaries, laps, streams and coverage through API and UI | M-004 | DATA-04 |
| [M-006](M-006.md) | Attach notes, RPE and intended purpose. Preserve edits through restore and replay | M-005 | DATA-05, DATA-09 |
| [M-007](M-007.md) | Weekly and monthly distance, duration, frequency, running days, elevation and coverage | M-005 | TRN-01 |

- [x] Reconcile hand-calculated totals. Show missing values, preserve notes and prevent duplicate workouts on replay and revision. [Period reconciliation](M-007.md#restored-copy-verification), [annotation history](M-006.md#implementation-record), and [sync replay](M-004.4.md#implementation-record) provide the evidence.

### Phase 2 — Training analysis

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| [M-009](M-009.md) | Version pace and HR zones independently. Show distributions, threshold and marathon-pace exposure | M-004, M-006 | TRN-02, TRN-06 |
| [M-009a](M-009a.md) | Surface starting-zone evidence and reviewable suggestions where a validated method applies | M-008, M-009 | TRN-06, PHYS-01 |
| [M-010](M-010.md) | Group recordings, correct segments and compare main effort with whole session | M-005, M-006 | TRN-07, TRN-09 |
| [M-011](M-011.md) | Separate external load, validated HR-based TRIMP and RPE load with grouped treadmill accounting | M-009, M-010 | TRN-03 |
| [M-012](M-012.md) | Add Training summary charts. Show 7/28/90-day trends, monotony, strain and descriptive acute:chronic comparisons | M-007, M-011 | TRN-04, EVAL-03 |
| [M-013](M-013.md) | Suggest grouping, workout structure and purpose with athlete corrections | M-009, M-010 | TRN-07–09 |
| [M-014](M-014.md) | Compare similar sessions, progression, hard-day spacing, interruptions and cutbacks | M-012, M-013 | TRN-08, TRN-10 |
| [M-015](M-015.md) | Identify and compare long runs by composition, drift, late execution and preceding load | M-011, M-013, M-014 | TRN-11–12 |
| [M-016](M-016.md) | Garmin HR reference and TRIMP backfill accepted, composite retained offline | M-011, M-012, Q-07 | TRN-05 |

**Training charts.** M-011 adds the achieved weekly and monthly load doughnuts. M-012 is the planned point for historical trend charts on the Training screen. Start with a weekly/monthly distance bar chart using the M-007 results, showing a distinct partial-period bar and gaps for unavailable values. Extend the visual language to trends as the load methods arrive. Carry forward the M-009 pace and heart-rate distribution bars and their coverage treatment when designing intensity trends. Keep the table and period drill-down.

**[M-013 design](M-013.md).** Revisit [unspecified run purposes](M-006.md#follow-up--unspecified-purposes-and-the-four-pillars) when designing how a run's intended purpose relates to the four training pillars. Compare suggestions with athlete-confirmed intent and preserve existing overrides.

- [x] Required exit evidence covers [dated zones and reconciled distributions](M-009.md#implementation-record), [grouped totals](M-010.md#implementation-record), [load calculations](M-011.md#implementation-record) and [descriptive comparisons](M-012.md#implementation-record). M-016 is optional and does not gate M-017.

### Phase 3 — Performance modelling

[Kaizen feature coverage](../kaizen-coverage.md) spans Phases 2–6.

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| [M-008](M-008.md) | Record races, time trials and context. Calculate reference equivalencies and baseline goal gap | M-005 | DATA-07, PERF-03, PERF-05–07 |
| [M-017](M-017.md) | Track PBs, race history, race reviews, historical performance curves and race-based Speed Ladder | M-008 | PERF-02–04, PERF-07, PERF-09 |
| M-018 | [Dated reference history, goal gaps, matched workout progression and treadmill pace edits](M-018.md#gate-b). Forecasts, ranges and fitness-based gaps await validation | M-017 | PERF-04–06, PERF-09–10, EVAL-02, TRN-17 |
| M-018a | [Review splits, running-only time and recovery exclusions](M-018a.md) | M-005, M-013 | TRN-16 |
| M-019 | [Compare work across ladder paces and examine marathon conversion](M-019.md) | M-014, M-015, M-017, M-018 | PERF-08, PERF-11 |
| M-020 | [Evaluate personal curves, forecast uncertainty and fitness-based goal gaps](M-020.md) | M-017, M-018, M-019 | PERF-03, PERF-06, PERF-09–10 |

- [ ] Reproduce signed goal gaps and historical views without future evidence. Distinguish results, equivalencies, estimates and goals.

### Phase 4 — Physiological development

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| M-021 | [Record linked or standalone assessments, lactate stages, field tests and lab protocols](M-021.md) | M-005, M-008 | DATA-06, PHYS-05–06 |
| M-022 | [Compare aerobic efficiency, steady pace–HR curves and durability under comparable conditions](M-022.md) | M-015, M-021 | PHYS-02, PHYS-04 |
| M-023 | [Estimate LT1/LT2, review zone revisions and show the athlete’s training paces](M-023.md) | M-009, M-009a, M-018, M-021, M-022 | PHYS-01, TRN-06 |
| M-024 | Separate measured VO₂max, Garmin estimates and independent estimates. Track laboratory economy | M-017, M-021 | PHYS-03–05 |
| M-025 | Assess eight dimensions with confidence, goal relevance, progress and targeted reassessment suggestions | M-018, M-019, M-022–024 | PERF-01, PHYS-07, EVAL-01–04 |

- [ ] Qualify incompatible protocols and correlated evidence. Show uncertainty and unknowns where evidence is insufficient.

### Phase 5 — Training blocks and planning

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| M-026 | [Save the next goal race and share it across Performance and Training](M-026.md). Maintain dated athlete preferences, constraints, objectives, blocks and phases | M-006, M-008 | DATA-08, PLAN-01, PLAN-09, PLAN-11 |
| M-027 | [Import or author training blocks](M-027.md), validate reusable workouts and review revisions | M-026 | PLAN-03, PLAN-09–10, DATA-09 |
| M-028 | Match planned sessions to actuals, review execution, adherence and suggested subdivisions | M-010, M-014, M-027 | TRN-10, PLAN-01, PLAN-08 |
| M-028a | [Goal-based weekly load targets and daily forecast](M-028a.md) | M-011, M-018, M-026, M-028 | TRN-13–15, PLAN-08, PLAN-11 |
| M-029 | Compare block execution, intended adaptations, maintenance and subsequent physiological and performance outcomes | M-025, M-028 | PLAN-02, PLAN-07–08, EVAL-03 |

- [ ] Preserve approved versions and reconcile planned versus actual training. Evaluate stimulus and outcomes separately.

### Phase 6 — Recommendations and collaboration

| ID | Outcome | Depends on | Requirements |
|---|---|---|---|
| M-030 | Curate sourced coaching principles and workout evidence with provenance | M-027, Q-18 | PLAN-05 |
| M-031 | Explain development and maintenance priorities from goals, evidence and constraints | M-029, M-030 | PLAN-04–05, EVAL-04 |
| M-032 | Draft, validate, compare, refine and explicitly approve proposals with revision history | M-027, M-031 | PLAN-05–06, PLAN-10, DATA-09 |
| M-033 | Add opt-in AI collaboration over minimised structured context with privacy and validation checks | M-032, Q-19 | PLAN-06, NFR-05 |
| M-034 | Review recommendation evidence and later block outcomes to inform subsequent proposals | M-029, M-032 | PLAN-07, EVAL-01 |

- [ ] Reject invalid proposals, cite evidence, retain feedback and require explicit approval. Manual planning remains usable offline.

### Final cross-screen review

[M-035 App-wide UI polish](M-035.md) follows the feature roadmap. The athlete supplies screenshots and descriptions to drive review of the built screens.

## Review gates

Move each deliverable through **Backlog → Design review → Ready → In progress
→ Implementation review → Complete**. Design approval permits scheduling.
Start implementation when authorised. Mark complete after athlete review.
For research-only work, record acceptance of the findings. Track unresolved
verification separately. Mark a blocker with its reason and next decision.

Split later milestones into reviewable steps when their design approaches.
Link each record here, update the board and register together, and check
phase exits only when the evidence is linked. A milestone on the roadmap
does not authorise implementation, personal imports or data sharing.
