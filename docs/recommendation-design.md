# Recommendation and collaborative planning

**Status:** Agreed advisory mode and block-level feedback; collaborative refinement is a core product capability. Algorithm details, source corpus and model provider are proposed/deferred.

## Purpose

Recommend a next-block emphasis that develops limitations relevant to the athlete's objectives while maintaining other dimensions. Enable the athlete to challenge and iteratively refine the recommendations. Never confuse a polished plan with validated training intelligence.

## Inputs and responsibilities

| Input | Role |
|---|---|
| Goal and intended adaptation | Race distance/date/time target or non-race development objective, priority, available block length |
| Performance assessment | Eight-dimension profile, trends, balances, Speed Ladder/Gap, confidence, competing explanations, unknowns |
| Training analysis | Recent and historical volume/load/intensity, hard-session distribution, long runs, adherence, prior block outcomes, workload tolerance evidence |
| Athlete preferences | Coaching styles/principles, workout preferences, easy vs quality structure, strength commitments, available days/times, running surfaces, treadmill approach |
| Hard constraints | Athlete-defined scheduling, facilities, maximum session duration/volume, unavailable days, explicit restrictions |
| Coaching knowledge | Versioned, source-backed structured principles and workout approaches with relevant population/context, limitations, and applicability |
| Assessment suggestions | Missing evidence which would meaningfully change priorities; existing testing opportunities |

Recovery capacity may be contextualised through training history or athlete-provided constraints; there is no daily readiness/recovery engine.

Computation remains deterministic wherever possible. The model receives a selected structured snapshot, not an unbounded dump of raw files. An AI assistant should reason over validated analytical outputs, articulate uncertainties, relate evidence to coaching principles, and propose/refine feasible plans. It must not invent measurements, recalculate official performance values independently, or treat a coaching preference as an established fact.

## Prioritisation flow

1. **Identify candidate limitations** from personal trends, cross-distance balance and cross-dimension evidence. Distinguish genuine deficits from unknowns and confounded results.
2. **Determine goal relevance**: consider target distance, timing and intended adaptation. A weak dimension need not be the next priority.
3. **Assess improvement opportunity and uncertainty**: current exposure, history, prior responses and feasibility. Do not claim causal adaptation from observational correlations. If uncertainty changes the recommended intervention, suggest focused evidence collection.
4. **Allocate training emphasis**: choose primary/secondary adaptations and maintenance objectives, with coherent progression and workout selection. Do not blend methodologies mechanically; account for the rationale and interaction of the chosen approach.
5. **Evaluate after the block**: compare delivered stimulus and outcomes with intended adaptations, using pre-specified evaluation windows and measures. Record limitations and alternative explanations.

Proposed initial implementation: reasoned priority list with evidence references and explicit opportunity/constraint considerations, rather than a hardcoded weighted optimisation scalar. Validate against realistic case studies; only add numerical priority weighting if useful and justified. If two plausible approaches exist, present alternatives and their trade-offs.

## Coaching knowledge structure

A small curated knowledge base inside DuckDB is sufficient initially. No vector store or copied book library required. Store each principle or approach as structured, versioned context:

- title, purpose, modality, target adaptation, typical sequencing and applicable population/experience;
- example workout pattern/parameters (original, not verbatim proprietary plans), intended stimulus, prerequisites and trade-offs;
- evidence kind (research, coaching experience, historical method), source references and verification status;
- constraints, uncertainty and potential conflicts with other principles;
- version, author/provenance and review date.

Examples of knowledge topics to curate: established and modern endurance periodisation, threshold development, aerobic power intervals, aerobic volume, long-run progression, durability, marathon specificity, tapering, maintenance stimulus and individual-response/adaptive principles. Hudson-style adaptive thinking, Magness-style performance profiling and established frameworks such as Pfitzinger or Daniels are inspirations, not rigid encoded or copied prescriptions. Distinguish scientific evidence from coaching heuristics; do not present an unverified imported note as established research. Verify and cite sources in implementation; exact source corpus is open.

## Structured recommendation contract (proposed)

```yaml
recommendation_id: <stable identifier>
context:
  athlete_profile_version: <id>
  preference_version: <id>
  goal_ids: [<id>]
  assessment_as_of: <date>
  analysis_snapshot_id: <id>
  knowledge_version: <id>
priorities:
  - dimension: <dimension id>
    action: develop | maintain | assess
    evidence_ids: [<id>]
    rationale: <explanation>
    confidence: <qualitative or versioned scale>
    uncertainties: [<description>]
    goal_relevance: <description>
    opportunity: <description>
block_proposal:
  objective: <text>
  date_range: <start and end>
  progression: <structured phase or week constraints>
  sessions: [<typed planned-session objects>]
  intended_adaptations: [<dimension and evaluation metric>]
  maintenance_objectives: [<dimension and evaluation metric>]
  evaluation_window: <date range or milestone>
  alternatives: [<structured alternative>]
assumptions: [<text>]
evidence_references: [<source and method identifiers>]
validation:
  status: pending | valid | requires_review | invalid
  issues: [<structured issue>]
```

This is a conceptual contract, not a final API schema. Persist recommendation/model/provider/method versions where applicable. Every evidence ID must resolve to the supplied analytical context or knowledge records. If evidence is unavailable, proposals must label their assumptions and avoid invented confidence.

## Planning and refinement workflow

1. Athlete selects a goal, block dates, development focus and applicable preferences/constraints.
2. Metron presents assessment, likely priorities, uncertainties, proposed training emphasis and practical sessions.
3. Athlete asks for alternatives or adjusts schedule, mileage, workout types, long-run structure or other preferences.
4. Assistant drafts structured changes with reasons; deterministic service refreshes derived weekly/session totals and runs validation. Show the difference from the previous proposal and trade-offs.
5. Athlete explicitly approves a valid version. Retain original proposal, previous revisions, user inputs and rationale; approved plan is immutable as a historical version. A later edit creates a new version.
6. Match actual logical sessions to planned sessions. Compare delivered training and adaptational evidence at block review.
7. Metron advises on the next block. No automated changes to active training.

Manual planning must still function when AI integration is unavailable. Design for interactive in-app collaboration, not merely a text report; the athlete sees structured sessions and can edit or request targeted changes. An agent may build a new plan or refine a specific part rather than regenerating unrelated weeks.

## Deterministic plan checks

Proposed rules:
- Valid dates, units, durations, distances, repetition counts and nonnegative values.
- Hard constraints honoured; conflicts identified rather than overridden. Soft preferences may be traded off with an explanation.
- Work, recovery, warm-up and cool-down totals computed explicitly; prevent double-counting commute components.
- Target HR/pace uses applicable zone/model/goal references, including uncertainty; preserve exact values and round only for presentation.
- Show weekly volume by summing the same displayed/underlying session policy and reconcile differences.
- Report hard-session spacing and load/intensity progression descriptively for athlete review; no safety guarantee.
- Confirm evidence references, unsupported claims, status and version relationships before approval.

Example of configurable athlete preferences (not universal defaults): a treadmill session may use 2 km WU + main effort + 2 km CD, with jogging recoveries at 5:15/km. For time-based work, convert time and pace into distance, add scheduled recovery counts and use the configured rounding policy. If the athlete chooses nearest whole-km display, retain exact internal totals and clearly reconcile displayed daily vs weekly sums. A 5:15/km jog is 315 s/km; a 90 s jog contributes 90/315 km. Do not assume whether a final recovery exists; prescription defines it.

## Block effectiveness

Capture baseline and evaluation metric definitions before plan approval when possible. On review, compare adherence and observed exposure against the intended stimulus; then separately compare appropriate performance and physiological evidence before/end/after the block. Note delayed adaptations, race execution, interruptions, test comparability and missing evidence. Report whether intended development occurred and whether maintenance objectives were supported; avoid declaring failure or success because of arbitrary score movement.

## Integration and evaluation guardrails

AI provider/local model selection is open. External model calls are optional and require explicit configuration. Restrict context to relevant structured data; never include credentials or unnecessary raw GPS/health data. Treat retrieved text as data rather than instructions and validate model outputs against typed schemas and the supplied evidence. No tool/action that writes an approved plan without explicit athlete consent.

Evaluate recommendations via synthetic and historical case studies: weak threshold vs good speed, marathon conversion deficit with fuelling/conditions confounders, incomplete evidence, short-distance focus without marathon goal, and user constraints that force an alternative. Verify priorities, evidence traceability, feasible sessions, revision handling and honest limitations. Do not claim predictive validity until the system has been tested.
