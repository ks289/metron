# Functional requirements

**Status:** Agreed feature scope unless labelled proposed/deferred. IDs are stable references for implementation and tests; they do not imply every capability must ship in the first release.

## Data and athlete context

| ID | Requirement |
|---|---|
| DATA-01 | Import historical Garmin running activities, followed by repeatable incremental ingestion. Garmin only initially. |
| DATA-02 | Preserve all original in-scope source payloads/files, including unused fields. Do not silently replace raw versions; reprocess without network access. |
| DATA-03 | Maintain canonical, provider-independent internal activity IDs; retain external IDs, provenance, import history and errors. |
| DATA-04 | Normalise necessary summaries, laps, time-series, running dynamics and available context. Expose missing or unreliable measurements explicitly. |
| DATA-05 | Support notes, session RPE, intended purpose and contextual observations; link to activities, logical sessions, dates, blocks or standalone assessments as appropriate. |
| DATA-06 | Support physiological assessment records, stages, measurements, protocols, conditions and optional activity links. |
| DATA-07 | Record races and time trials, official distance/time, conditions, execution notes and optional activity associations. |
| DATA-08 | Maintain editable athlete profile, goals, training style, preferences and hard constraints, with effective dates/history where relevant. |
| DATA-09 | Preserve manual data, corrections and approved plans across syncs/reprocessing; backup and restore them with the raw archive and database. |

## Training analysis

| ID | Requirement |
|---|---|
| TRN-01 | Report distance, duration, frequency, days/week, elevation and weekly/monthly trends. |
| TRN-02 | Analyse pace/HR distributions separately, athlete-specific zone time, threshold and marathon-pace exposure, and intensity distribution (polarised, pyramidal, threshold-heavy) with method stated. |
| TRN-03 | Report separate external load (distance/duration/elevation/intensity), internal HR-based TRIMP and optional session-RPE × duration. Show achieved weekly and monthly load distributions with coverage, and compare with targets when a target model is available. |
| TRN-04 | Report rolling 7, 28 and 90-day summaries; descriptive acute:chronic comparison, monotony and strain. |
| TRN-05 | Support an optional transparent composite load score as well as individual load metrics. Do not claim direct fitness or injury-risk measurement. |
| TRN-06 | Maintain LT1/LT2-based three-domain foundation, separate pace and HR boundaries, evidence from lactate, field assessment and race results. Suggest changes; athlete confirms. Preserve effective historical versions. |
| TRN-07 | Automatically classify sessions with athlete corrections. Detect warm-up, work intervals, recoveries, cool-down, and progression/pace segments. |
| TRN-08 | Store intended purpose separately from detected session structure/stimulus; evaluate response and compare similar sessions on structure and performance. |
| TRN-09 | Allow a logical session to comprise one or more activities (e.g. outdoor warm-up, treadmill main effort and cool-down). Suggest grouping and allow manual grouping/ungrouping without merging raw activities or double-counting. |
| TRN-10 | Report training progression and consistency: changes in volume/intensity, hard-session distribution/spacing, recovery/cutback periods, plan adherence, interruptions and descriptive flags. Support manual correction of inferred periods. |
| TRN-11 | Identify long runs through hybrid fixed/relative evidence and manual correction. Non-exclusive types: easy aerobic, steady/LT1, progressive, fast finish, marathon pace, threshold and mixed intensity. |
| TRN-12 | Compare all long runs and structurally similar long runs: distance, duration, quality volume, intensity, HR/pace drift, late-session execution, preceding load and contribution to overall load. Evaluate general endurance and goal-specific objectives. Unusually large long runs are not a selected dedicated progression-flag category; they may still be inspected via long-run analysis. |

## Performance and physiology

| ID | Requirement |
|---|---|
| PERF-01 | Assess aerobic capacity, aerobic efficiency, threshold, speed/aerobic power, endurance, durability, running economy and goal-dependent marathon-specific fitness. |
| PERF-02 | Maintain achieved race performances/PBs separately from estimated current capabilities and goals. Track progression and historical curves. |
| PERF-03 | Fit a baseline Riegel performance curve across 3k, 5k, 10k, HM and marathon; develop athlete-specific models when sufficient comparable evidence exists. |
| PERF-04 | Support race-based and fitness-based Speed Ladders separately, with deviations from a reference curve and change over time. |
| PERF-05 | Support goal-relative Speed Gap: equivalent times/pace for shorter distances, actual/current estimated adjacent pace gaps, target-implied gaps, per-distance deficits and confidence. |
| PERF-06 | Distinguish mathematical equivalency, evidence-based predicted performance and athlete-defined goal. |
| PERF-07 | Record course/environment and race execution context; adjust only when supported, otherwise qualify or exclude. |
| PERF-08 | Assess marathon-specific conversion using MP sessions, MP volume, long-run composition, late-session maintenance and marathon results relative to shorter performances. |
| PHYS-01 | Estimate LT1/LT2 from combined evidence, prioritising reliable assessments. |
| PHYS-02 | Model aerobic efficiency through fixed HR-range benchmarks and continuous pace–HR relationships under comparable conditions. |
| PHYS-03 | Retain Garmin VO₂max estimates separately from independent performance-based estimates; distinguish both from measured VO₂max. |
| PHYS-04 | Support rolling trends and discrete assessment milestones. Adjust for confounders where reliable; otherwise filter/qualify. |
| PHYS-05 | Support lactate step tests, field threshold tests, time trials, standardised aerobic-efficiency/durability tests, laboratory VO₂max and laboratory running economy (delegated default). |
| PHYS-06 | Provide standard and custom assessment protocols, link to recordings or enter standalone, prioritise same-protocol comparisons and qualify comparisons across protocols (delegated default). |
| PHYS-07 | Recommend targeted assessments and adaptive reassessment where meaningful gaps in evidence affect decisions; avoid unnecessary testing (delegated default). |

## Evaluation and training intelligence

| ID | Requirement |
|---|---|
| EVAL-01 | Evaluate personal progression, balance across qualities and goal relevance together; external population benchmarks are not required initially. |
| EVAL-02 | Classify evidence as measured, observed, estimated or inferred; each metric has confidence informed by quality/completeness, recency, repeatability, independent corroboration and confounders. |
| EVAL-03 | Support short (2–6 weeks), medium (6–16 weeks), long (6–24 months+) and user-defined block analysis, with full historical context available. |
| EVAL-04 | Provide qualified estimates when defensible, otherwise state insufficient evidence and suggest how to resolve it. Avoid double-counting correlated evidence. |
| PLAN-01 | Athlete defines blocks, phases, objectives, target races and intended adaptations; Metron analyses structure and suggests subdivisions. |
| PLAN-02 | Compare blocks by volume, intensity, distribution, workout progression, long runs, consistency, physiological and performance outcomes. Evaluate block effectiveness against intended adaptations, plus maintenance context and suitable follow-up. |
| PLAN-03 | Maintain planned sessions separately from completed sessions, with manual definition initially and future external plan-import capability. |
| PLAN-04 | Identify training priorities based on weakness, goal relevance and opportunity to improve, accounting for training history and constraints. Recommend development stimulus and maintenance for other qualities. |
| PLAN-05 | Use evidence-informed coaching principles, structured preferences and constraints to produce strategic priorities and practical workout/plan suggestions. |
| PLAN-06 | Provide advisory output; enable in-app collaboration to question, refine and approve draft plans. Persist original proposal, feedback, revisions and approved plan separately from actual training. |
| PLAN-07 | At block milestones/end, evaluate whether the intended adaptation occurred; use results to inform subsequent blocks, not automatic daily changes. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | Personal, local-first browser application. Core ingestion/reprocessing and analytics should work offline from local data. |
| NFR-02 | Repeatable deterministic calculations, versioned methods, fixtures, provenance, confidence and clear missing-data handling. |
| NFR-03 | Minimal storage technologies: raw archive + DuckDB; Polars for appropriate transformations. No separate operational database or parquet store without demonstrated need. |
| NFR-04 | Maintainability: typed interfaces, validation, migrations, tests, linting, documented design and error handling. |
| NFR-05 | Personal data/credentials protected locally; external data/model egress explicit and minimised. |
| NFR-06 | Local single-process write ownership, reproducible analytical outputs, backups and recovery of irreplaceable manual data. |
| NFR-07 | Responsive, accessible UI; units and time windows consistent. Distinguish unavailable, low-confidence, stale and measured data. |
| NFR-08 | No injury-risk classification, medical diagnosis or automatic training plan approval; no daily wellness/readiness monitoring in initial scope. |

See [implementation plan](implementation-plan.md) for phases and acceptance criteria, and [analytics methodology](analytics-methodology.md) for candidate calculation definitions.
