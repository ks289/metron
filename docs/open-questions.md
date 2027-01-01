# Open questions and validation register

No additional product questions block initial implementation. Resolve these as work reaches them. Prior design conversations explicitly allow methodology to be firmed up during coding. Do not silently replace unknowns with arbitrary defaults.

| ID | Question | When / expected output |
|---|---|---|
| Q-01 | Which authorised Garmin access route and data format(s) are actually available, with what terms, authentication, rate limits, history and streams? | Phase 0 integration spike; document verified official/access/export options, sample coverage and offline fallback. |
| Q-02 | Does the preferred Python 3.15 toolchain support all selected dependencies? What package/frontend tooling versions work in the existing repo? | Phase 0 compatibility check and lockfile. Agree any fallback rather than guessing. |
| Q-03 | Actual Garmin fields, time semantics, running dynamics units, treadmill corrections, lap/step metadata and missingness? | Phase 0/1 fixture audit; canonical mapping and quality rules. |
| Q-04 | DuckDB concurrency, migration, backup/restore and raw/DB consistency approach? | Phase 0/1 prototype and recovery test including manual records. |
| Q-05 | Exact sync checkpoint, revisions/deletion policy, incremental look-back and source conflict handling? | Phase 1 verified ingestion behaviour. Multi-provider deduplication deliberately deferred. |
| Q-06 | Initial TRIMP variant, dated resting/max HR inputs, data coverage, RPE scale/protocol, monotony/strain edge cases? | [M-011](work-items/M-011.md) implements TRIMP, coverage and RPE duration rules. The athlete accepted [M-012](work-items/M-012.md#acceptance) with monotony and strain. |
| Q-07 | Is a composite score meaningful? What normalisation/weights and missing-data requirements avoid correlated load double-counting? | [M-016 results](work-items/M-016.md#composite-results) favour displaying the paired relative loads separately. [Accepted](work-items/M-016.md#acceptance). Keep the composite offline. |
| Q-08 | Zone boundary protocol, intensity distribution methods, MP bands, benchmark windows and exact classification thresholds? | Phase 2/4. [M-009](work-items/M-009.md#fit-gap-audit) validates a one-second first method on the supplied runs and checks one older recording. Timer fallback, band defaults, and training style labels remain open. |
| Q-09 | Session matching/grouping heuristics, treadmill calibration, auto/manual segmentation interactions? | [M-010](work-items/M-010.md) implements grouping and segment corrections. [M-013](work-items/M-013.md) proposes broader grouping, structure and purpose suggestions. Broader treadmill calibration remains open. |
| Q-10 | Long-run relative thresholds, comparable steady windows, durability exclusions, hard-session spacing and progression flag calibration? | [M-014](work-items/M-014.md#implementation-record) implements descriptive spacing and weekly flags. [M-015](work-items/M-015.md#acceptance) is accepted with the documented long-run thresholds and steady-window coverage. |
| Q-11 | Model distance/recency eligibility, reference exponent, personalised fit robustness and uncertainty, race adjustment policies? | Phase 3; compare held-out performance results; distinguish equivalent from predicted. |
| Q-12 | Credible fitness-based race estimates from workouts and threshold evidence; marathon conversion method and validation? | [Indoor check](work-items/M-018.md#indoor-follow-up) found one useful pair but no replicated comparisons. Direct comparisons and dated references approved. What validation in M-020 would justify publishing race adjustments? The [M-019 experiment](work-items/M-019.md#restored-archive-experiment) compared provisional widths and continuity. The live corrections were verified and M-019 was accepted. [M-020 Gate A](work-items/M-020.md#gate-a-implementation-record) found zero strict forecasts and one retrospective baseline outcome. Five confirmed chip results are now saved. [Gate B](work-items/M-020.md#gate-b-release-decision) found no paired evidence to release a personal forecast. |
| Q-13 | LT1/LT2 estimation methods, lactate protocol rules, comparable pace–HR models, independent VO₂ estimate/terminology and economy proxies? | [M-009a](work-items/M-009a.md) reviews evidence availability and starting-zone suggestions. M-023 validates the fuller assessment workflow in Phase 4. |
| Q-14 | Metric-level confidence scale and meaningful change rules, evidence minimums, recency decay and correlated-evidence handling? | Develop with each metric; calibrate and document; avoid universal arbitrary weights. |
| Q-15 | Standardised assessment templates, safety/applicability, reassessment cues, allowed cross-protocol comparisons? | Phase 4 assessment design, delegated product defaults retained. |
| Q-16 | How should overlapping goals/blocks, interruptions, delayed adaptations and evaluation windows behave? | Phase 5; date and association constraints with examples and tests. |
| Q-17 | Which local block format, session schema, rounding, matching and retroactive revision rules? | Phase 5. Test import and manual entry against the same plan model using a sample block. |
| Q-18 | Which training/coaching sources, evidence grading, metadata and knowledge update process are appropriate? | Phase 6; produce verified bibliography and structured records rather than unconfirmed claims or copyrighted copies. |
| Q-19 | AI integration provider/local models, data/privacy consent, context limits, validation and test fixtures? | Phase 6; opt-in and minimise disclosure, manual fallback. |
| Q-20 | Final UI navigation, visualisation library, component choices, performance budgets and accessibility testing? | Confirm with actual vertical slices, design for clear evidence/uncertainty. |
| Q-21 | Which averaging window, weighting, elevation handling, goal-to-load model and forecast assumptions hold up on historical weeks? | [M-028a](work-items/M-028a.md). Validate units, uncertainty and feasibility before adopting a formula. |

## Decision triggers requiring athlete involvement

- Change in product scope (daily readiness, injury prediction, commercialisation, additional external providers).
- Significant stack or storage change, destructive migration or external data transfer.
- Choosing among meaningfully different analytical interpretations where evidence is inconclusive.
- Hard constraint changes, approval of training zones and active plans.

All other implementation details can be iterated through small prototypes, documented tests and design decisions.

## Phase 0 evidence

Q-02 has [local compatibility results](work-items/M-001.1.md) for Python 3.15.2
and the browser toolchain. The athlete approved the dependencies and confirmed the build and integration tests passed. Q-02 is resolved for this local baseline.

Q-01 has a [documented Personal API route and proposed probe](work-items/M-002.1.md).
Account-level coverage, applicable supplemental terms, historical depth and
effective quotas remain open. Q-03 and Q-05 remain provisional pending evidence.

[M-002.2](work-items/M-002.2.md) verified Q-01 authentication and original FIT
retrieval on three runs. Q-03 has evidence on duration, dynamics and repeat
fields. Q-05 still requires revision and historical coverage experiments.

[M-002.3](work-items/M-002.3.md) records approved Q-03 mappings and contract
tests. [M-003.4](work-items/M-003.4.md#private-easy-run-check) verified one
archived FIT summary against two decoders. This covers running session
fields only. Stream semantics and Connect edits still need separate checks.

Q-06 clarification — the athlete reports independent 1–10 ratings for each
recording, including each leg of a grouped workout. [M-010](work-items/M-010.md#implementation-record)
verified the FIT encoding and selected the whole treadmill recording's
effective rating as the grouped session's displayed RPE. Connect-only scale
conversion remains open. M-011 applies the confirmed treadmill rating to all
member timer minutes once, with each contribution assigned to its recording date.

Q-04 has [local lifecycle evidence](work-items/M-003.1.md#implementation-record)
for ownership, concurrent reads, serial writes and shutdown. DuckDB can create
a missing file during writable open, so external maintenance requires downtime.
[M-003.3](work-items/M-003.3.md#implementation-record) adds local evidence for
schema checks, transactional upgrades, manifest recovery and read-only
reconciliation.

Q-05 has [offline revision and approval evidence](work-items/M-003.5.md#implementation-record).
Account-scoped identity, metadata revisions, checkpoints and remote deletion
handling remain open for M-004.

Q-04 has [local recovery evidence](work-items/M-003.6.md#implementation-record) for v3 and a test-only schema with manual records. The athlete accepted this Phase 0 proof. Repeat the drill as production annotations and plan tables arrive.

[M-004.1](work-items/M-004.1.md#implementation-record) is accepted. Its
three-export comparison supports Q-03 for the sampled cadence and dynamics
fields. Device variation and gap interpretation remain open.
[M-004.2](work-items/M-004.2.md#implementation-record) verified matching
owner fields, two bounded searches, original download, an offline overlap
and credential-free replay. Metadata-only changes were tested synthetically.
Q-01 and Q-05 remain open for multi-page history, quotas, real remote edits,
persistent backfill checkpoints, look-back, missing originals and deletions.

[M-004.3](work-items/M-004.3.md#implementation-record) verified multi-page
search, dense-window splitting, a controlled restart and offline replay of
28 real days. Q-01 and Q-05 still need an independently evidenced earliest
run, multisport coverage, full-range limits, handling of older formats,
and an incremental edit and deletion policy. A verified historical job
is not an incremental sync cursor.

[M-004.3b Gate A](work-items/M-004.3b.md#gate-a-results) estimates 548
API rows in 692 days. Q-01 and Q-05 still lack independent earliest-date
or inventory evidence and a verified multisport leg. Only one device
product and single-session FITs appeared in the nine downloads.
[Gate B](work-items/M-004.3b.md#gate-b-results) verified 548 unique
IDs over the frozen range. Each had a selected recording. One 429
occurred and the subsequent request respected the cooldown. This does
not establish a standing quota.

[Accepted incremental sync](work-items/M-004.4.md#implementation-record)
records the approved explicit trigger, seven completed days of overlap,
catch-up, provisional today and fresh detail and original reads. Both
live runs completed. The athlete approved a separate optional period comparison.
[M-004.5](work-items/M-004.5.md#implementation-record) reconciled the local
snapshot. No comparable independent listing was supplied. Remaining
uncertainties include older changes beyond
the overlap, independent inventory coverage and evidence for removals.
Real edits, changed sports and multisport examples remain unverified.

[Q-20 activity explorer](work-items/M-005.md#implementation-record) uses
dedicated list and detail routes, Tailwind and a bounded signal chart.
Local latency and a narrow browser layout were checked. Broader browser
and assistive-technology verification remain open.
