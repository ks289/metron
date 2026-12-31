# Analytics methodology

**Status:** Agreed analytical scope and proposed calculation specifications. Candidate algorithms, constants and thresholds are not yet validated. Implement incrementally, document supporting research before adopting a method, and check real/sample data quality. The intention is a rigorous practical application, not a collection of unvalidated fitness scores.

## 1. Measurement contract

Every metric has a stable ID, calculation/version and parameters, unit, scope (sample/segment/activity/session/day/week/block/assessment), observation date, analysis window/as-of, required data/coverage, exclusions, evidence type, provenance, relevant zone/model version, confidence factors and limitations. Return unavailable with a reason if evidence is insufficient. For higher-level conclusions retain underlying evidence links.

Evidence classes:

| Class | Examples |
|---|---|
| Measured | Lab-measured oxygen uptake, lactate concentrations; threshold derived from a lactate curve is an estimate supported by measurements |
| Observed | Official race results, recorded activity metrics, reported RPE |
| Estimated | Garmin VO₂max, field threshold pace estimate, race prediction |
| Inferred | Likely limitation, likely delivered stimulus, detected session type |

These are evidence types, not fixed numerical weights. Confidence depends on data quality/completeness, recency, repeatability, agreement between independent sources and contextual confounders. A recent, appropriately recorded race can be stronger evidence for race capability than an old lab assessment. Two derived metrics based on the same activity are correlated evidence, not independent votes.

Suggested implementation: store separate factor values or judgements with reasons, then a versioned metric-level confidence value and optional display label. Until calibrated, treat scores as ordinal/heuristic indicators (not probabilities). Do not invent default weights or aggregate missing evidence as poor performance. Where necessary return a range and qualified estimate, not spurious precision.

### Time and quality policy

- Short-term windows: 2–6 weeks; medium: 6–16 weeks; long: 6–24 months+. User-defined blocks and full history remain accessible. Exact defaults per metric to be chosen during implementation.
- Use athlete-local calendar boundaries; rolling windows are date-based and state the as-of date.
- Use valid sample duration rather than number of samples for time-weighted metrics, supporting irregular recording and gaps. Define device timer pause handling explicitly. Do not extrapolate across long missing segments.
- Compare comparable terrain, indoor/outdoor surface, pace profile, effort, environment and pre-session load. Correct only with a validated model; otherwise filter/qualify. Record exclusions and denominator coverage.
- Smoothing, minimum valid duration, recency weights, missingness thresholds and meaningful-change thresholds must be metric-specific, tested and versioned.

## 2. Training stimulus

### Volume and distribution

Compute distance, active duration, elapsed duration (where meaningful), elevation gain, days run, recording and logical-session counts. Sum canonical recordings once; order and grouping do not change totals. Report day/week/month/block summaries and relative changes where denominators are nonzero. Separate partial/missing import periods from confirmed rest days.

Compute pace and HR distributions independently using validated sample intervals. Use total valid time (or distance, where explicitly reported) and show uncovered time. Mark zone versions and analysis mode (historical zones vs current reanalysis). Report time/distance around LT1, LT2 and marathon pace with explicit target bands; MP is not a fourth physiological domain.

Intensity distribution can be viewed using time-in-zone and session-purpose methods; distinguish these because their results differ. Report actual percentages/breakdowns before assigning polarised, pyramidal or threshold-heavy labels; define classification rules and version them rather than forcing a label. Repetitions and recoveries are distinct; HR lag can misclassify short intervals, so pace and session structure matter too.

### Training load

Maintain separate load dimensions:
- External: distance, duration, elevation and intensity exposure; avoid pretending km and elevation metres share a unit.
- HR-based internal load: TRIMP. Proposed first spike evaluates an established HR-reserve formulation; candidates use a normalised intensity fraction `(HR - HRrest)/(HRmax - HRrest)` with time and intensity weighting. Confirm the chosen formula, applicable athlete parameters, units, sample vs session aggregation and reference implementation before shipping. Use appropriate dated manual/profile HR values; no daily resting-HR ingestion required.
- Perceived internal load: session RPE × duration in minutes (arbitrary units). Proposed CR10-style 0–10 scale, with consistent recording protocol; no imputation for missing RPE. For grouped workouts, avoid assigning both component and session RPE to the same total.
- Intensity exposure: time/distance in pace and HR zones, separately.

Rolling 7/28/90-day totals and daily means (clearly labelled); include rest days only when coverage is known. For a descriptive 7:28 acute:chronic example use `(sum_7/7)/(sum_28/28)`, with overlapping windows explicitly labelled; evaluate uncoupled alternatives later. Return unavailable for zero chronic load, incomplete history or invalid coverage.

Proposed monotony/strain definitions for a selected load measure: weekly monotony = mean daily load / standard deviation of daily load; strain = total weekly load × monotony. Specify SD convention (proposed population SD across seven calendar days); zero variance makes monotony/strain undefined. These and acute:chronic comparisons are descriptive only, not safety thresholds or injury predictions.

Composite load: agreed capability, deferred until separate metrics are tested. Define a versioned normalisation/reference scale before combining dimensions, avoid double-counting volume/intensity already embedded in TRIMP/RPE, document weight choice and required coverage, compare sensitivity with separate loads. Do not ship an arbitrary weighted number merely to fill a chart.

### Individual intensity domains

Physiological foundation: below LT1, LT1 to LT2, above LT2, with separate pace/speed and HR definitions. Proposed boundary convention: classify in increasing speed/HR order; lower bound inclusive for the next domain. Faster pace (smaller seconds/km) corresponds to higher speed. Missing boundary means that axis cannot classify all domains.

LT1/LT2 estimation draws on lactate tests, field assessments/workouts and races, prioritising quality and protocol. Garmin threshold values may appear as supplementary estimates but were not selected to establish authoritative boundaries. Allow alternative display/analysis mappings (e.g. five zones) only with explicit definitions; the three-domain approach remains the analytical foundation. Propose updated versions; athlete approves. Retain historical effective dates and support optional recalculation against current zones. Disagreement between pace and HR is information, not a reason to force agreement.

### Session structure and execution

- Start with recorded laps/steps where available, then validate heuristic segmentation against observed pace, duration, rest and HR patterns. Detect WU, work, recovery, CD, and progression/pace segments. Do not treat every Garmin lap as a true repetition.
- Preserve detected tags and manual correction history. Intended purpose (plan/athlete) differs from detected stimulus (evidence).
- For interval/segment summaries: duration, distance, pace = total time / total distance, time-weighted HR where covered, work and recovery time, repeatability and late-vs-early execution. Compare like-length/intensity repetitions; exclude planned progression from simple fade calculations.
- Compare sessions by prescription (work/recovery structure, target intensity, total work, environment) and performance/response; don't treat different interval sets as equivalent.
- For split treadmill sessions, calculate main-work metrics from the main effort and total training load from all actual recordings; no time-series fabrication across gaps.

### Long runs and durability

Identify via hybrid absolute/relative thresholds and athlete override; choose calibration against the athlete's distribution of training durations and block context. Non-exclusive classifications: easy aerobic, steady/LT1, progressive, fast finish, MP segments, threshold segments, mixed intensity. Compare all long runs and structurally similar subsets.

Report duration and distance, intensity distribution, quality volume, fast finishes, load contribution and recent preceding load. Assess general endurance and current objective separately.

Illustrative early/late efficiency comparison for comparable steady windows:
```text
efficiency_i = mean_speed_i / mean_HR_i
decoupling_pct = 100 * (efficiency_early - efficiency_late) / efficiency_early
```
Positive means efficiency fell by this convention. State segment selection, exclusions and coverage; use consistent warm-up exclusion and comparable conditions. Do not apply this blindly to intentional progression, hills, stop/start running, interval workouts or invalid HR. Evaluate pace change at similar HR, HR change at comparable pace, late-session pace fade and workout execution separately. Do not infer a particular physiological mechanism from drift alone.

### Progression and blocks

Compare volume/frequency, intensity exposure, weekly structure and hard-session spacing, workout progression, long runs, consistency and plan adherence, physiological and race/fitness outcomes. Detect possible cutback/recovery phases relative to local history and allow labels/corrections. Flag abrupt volume or intensity changes, close hard-session spacing and interruptions descriptively, with configurable thresholds and evidence, not generic risk percentages.

Block effectiveness: pre-specify intended adaptations and maintenance objectives and compare baseline vs end/follow-up evidence in comparable conditions. Preserve planned vs delivered stimulus; avoid scoring a block as unsuccessful solely because race performance did not change.

## 3. Physiological development

| Dimension | Selected metrics | Interpretation limits |
|---|---|---|
| Aerobic capacity | Garmin VO₂max trend, 3k/5k performance, short interval performance | Race/interval ability is an indirect proxy; distinguish measured VO₂max |
| Aerobic efficiency | Pace at comparable HR, continuous HR–pace trend, aerobic decoupling | Sensitive to context, HR drift and measurement quality |
| Threshold development | Lactate results/curve, estimated threshold pace and HR, threshold workout performance | Protocol-specific; threshold estimates are not exact measurements |
| Speed / aerobic power | 3k/5k performance, short interval pace/repeatability, faster-than-threshold performance | Aerobic power and pure speed not identical; avoid causal conclusions |
| Endurance | Long-run duration/distance progression, 10k/HM performances, ability to sustain volume | Training exposure is supporting context, not proof of adaptation |
| Durability / fatigue resistance | Long-run pace/HR drift, late-session fade, performance under accumulated load | Control intentional pacing, course, fuelling and conditions |
| Running economy | Pace at comparable HR, pace relative to measured VO₂, laboratory economy measurements | Pace/HR is an indirect proxy and must not be labelled direct economy |
| Marathon-specific fitness | MP workouts and volume, marathon-specific long runs, race performance/pacing | Goal-dependent; execution, course and fuelling can explain deviations |

### Aerobic efficiency

Create fixed HR-band benchmarks (median/robust estimate of speed in eligible steady segments, with sample/runs count and spread). Also fit a continuous speed–HR relationship where plausible, initially compare robust regression candidates over supported intensity ranges; do not extrapolate outside observed coverage. Use repeated comparable runs, separate treadmill/outdoor contexts unless validated calibration exists, and compare estimates at common HR values. For efficiency trends report improvement direction and magnitude with uncertainty.

### Threshold and lactate assessments

Store stage-by-stage pace/speed, HR, lactate, duration, sample timing and protocol. Plot actual measured points; maintain derived candidate LT1/LT2 estimates with method/version and supporting stages. Avoid treating fixed lactate cutoffs as universal thresholds. Select protocol-appropriate estimation method after reviewing sources and test data. Field and race-based evidence can support or qualify estimates, not substitute for nonexistent measurements. Pace and HR boundaries can have different confidence and dates.

### VO₂max and running economy

Retain three distinct concepts: measured VO₂max (when available), vendor-estimated VO₂max and separately modelled performance-based aerobic fitness/VO₂max estimate candidate. A race-equivalence score or wearable-derived estimate must not silently be labelled a physiological measurement. Validate independent estimator and terminology before displaying numeric oxygen uptake estimates. For running economy, prefer directly measured submaximal oxygen/energy cost at a stated speed and protocol; use pace/HR efficiency as corroborating indirect evidence only.

### Assessments (delegated defaults)

Support templates and custom protocols: lactate step, field threshold, time trial, standardised aerobic efficiency, standardised durability, lab VO₂max and lab economy. Standalone and linked-to-recording entry. Prioritise same-protocol comparisons with compatible conditions; qualify cross-protocol comparisons. Recommend targeted reassessments when a meaningful uncertainty or block objective warrants them, preferably via existing runs/races when appropriate. Frequency should be adaptive, not a mandatory fixed testing schedule. Do not provide prescriptive lab/test protocols until evidence, safety and applicability have been reviewed.

## 4. Performance modelling

### Baseline curve

Initial mathematical reference: Riegel power law, with a proposed starting exponent of 1.06 (configurable/versioned and subject to validation, not an athlete-specific truth).
```text
T(D2) = T(D1) * (D2 / D1)^k
pace_sec_per_km = T_seconds / (D_metres / 1000)
```
Use official race/time-trial distances and times where available. Standard distances: 1500, 3000, 5000, 10000, 21097.5, 42195 metres. Keep evidence recency, race execution, environmental context and comparability. When enough distinct-distance comparable data exist, consider weighted robust fit `log(T) = a + k*log(D)`, with confidence/fit diagnostics and bounded extrapolation; choose eligibility, recency weighting, robustness, priors and fit criteria during implementation. Check out-of-sample accuracy before adopting a personalised model.

Avoid circular assessment: a curve fitted to an athlete's own race times may explain their existing performance imbalance and hide a weak link. Show a consistent reference curve (or leave-target-out comparison when feasible) separately from athlete-specific prediction. Record anchor(s), model type and exclusions. Do not infer missing performances as observed data.

### Pace terminology

Use the same terms in controls, legends, tooltips, tables, accessible names and summaries.

| Term | Meaning |
|---|---|
| Actual result / actual pace | A recorded finish and its average pace at that event distance. |
| Race reference / reference pace | A comparison based on a named race and date. Label converted values as equivalents. |
| Goal time / goal pace | The athlete's chosen race ambition. Label conversions to other distances as goal equivalents. Reserve workout targets for prescribed steps. |
| Work pace | Pace over completed work, with any athlete correction identified. Keep planned targets separate. |
| LT1 / LT2 pace | A dated threshold reference with its evidence source. Proximity to that pace does not establish effort, purpose or a physiological measurement. |

For the proposed M-019 view, use **Faster / In range / Slower** in that order. Name the comparison distance, source and bounds next to the legend. Expand to “Faster than the range”, “Within the range” and “Slower than the range” when space permits. For dated ranges that change across a period, show the bounds for each contributing session. Use “No reference” when comparison is unavailable. These labels describe relative pace only. Keep workout purpose and intensity zones independent. Use min/km for pace and s/km for signed differences, with positive meaning slower for work minus reference.

### Speed Ladder

Maintain a race-based ladder (actual recent selected evidence, distinct from lifetime PBs) and fitness-based ladder (explicit estimates with confidence). Display times, paces, dates, evidence class and model reference. Compare actual/estimated vs expected time:
```text
residual_pct = 100 * (observed_or_estimated_time - reference_time) / reference_time
```
Positive residual = slower than reference. Identify changes in residual shape and adjacent gaps across distances; absence of evidence can itself be a finding. Keep achieved PB history, current representative race evidence, estimated current capacity, equivalent performance, modelled prediction and goal separate.

### Speed Gap (goal backwards)

For a chosen target distance and time, compute target-implied equivalent times at shorter distances using an explicitly selected reference model. Display alongside current representative actual results and/or current fitness estimates in distinct views.

```text
gap_short_to_long = pace_long - pace_short     # seconds/km
target_gap = target_equivalent_pace_long - target_equivalent_pace_short
gap_difference = current_gap - target_gap
per_distance_deficit = current_pace - target_equivalent_pace
```

Positive gap means slower pace at longer distance; positive deficit means current pace is slower than target-implied. Use adjacent modelled distances and retain signs. Never substitute a goal value for missing actual performance. Report non-adjacent comparisons explicitly if intermediate data are missing. The per-distance deficit and the gap difference answer different questions: an athlete can display the desired gap pattern while remaining slower at every distance.

Example, purely illustrative, target 3:00:00 marathon and reference k=1.06 (rounded for display only):

| Distance | Equivalent time | Pace /km | Target gap from preceding shorter distance |
|---|---:|---:|---:|
| 3k | 10:55 | 3:38 | — |
| 5k | 18:46 | 3:45 | 6.80 s/km |
| 10k | 39:08 | 3:55 | 9.56 s/km |
| HM | 1:26:20 | 4:06 | 10.76 s/km |
| Marathon | 3:00:00 | 4:16 | 10.43 s/km |

These are mathematical equivalencies, not strict prerequisites or guaranteed results. A larger gap may suggest weaker performance at the longer distance, an outstanding shorter-distance performance, or a race/context confounder. Use corroborating training and physiological evidence for recommendations. Historical views use explicit as-of dates and model versions; avoid future-data leakage in historical backtests.

### Marathon-specific conversion

Assess shorter-distance reference fitness separately from marathon readiness/performance. Combine MP work pace and repeatability, total MP exposure, long-run composition, late-session degradation and actual marathon performance relative to credible shorter-distance evidence. Record pacing, fuel and conditions if supplied. Do not deduct an arbitrary time penalty or predict a marathon result from a single short race. Develop a calibrated prediction model only after validation; return an appropriately qualified reference and evidence profile beforehand.

## 5. Assessment logic

Evaluate each dimension using personal progression, balance and goal-relative demand. Start with traceable metric summaries and evidence-linked hypotheses rather than a forced overall fitness score.

Proposed dimension assessment contract:
- trend (improving/stable/declining/uncertain);
- evidence-supported relative strength/limitation (or not established);
- relevance to current objective (high/medium/low with rationale, or not applicable);
- evidence IDs and conflicting evidence;
- estimated change, uncertainty and context;
- possible alternative explanations and next assessment.

Choose meaningful-change and minimum-evidence rules per metric based on measurement noise, typical variation and validation, not a universal percentage. A performance residual does not by itself identify a physiological cause. Insufficient data is not weakness. Goal relevance and improvement opportunity lead into [recommendation design](recommendation-design.md).

## 6. Method validation

For every new calculation: locate authoritative literature or primary methodology, record formula/domain/assumptions/version, design fixtures and edge cases, check against a trusted hand calculation or reference implementation, test missingness and unit conversions, validate on appropriate real history, document where the metric fails. Use retrospective as-of evaluation and held-out results where fitting/predicting; avoid tuning on the outcomes used to evaluate accuracy.

Candidate research areas (not yet a verified bibliography): Riegel/race equivalence, Banister-style TRIMP and session-RPE, Foster-style monotony/strain, threshold measurement and three-domain intensity distribution, durability/decoupling, performance profiling and balanced training principles. Curate sources during implementation rather than asserting unverified research claims or copying entire coaching books.
