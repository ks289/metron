# Product vision

**Status:** Agreed direction, v0.1.

## Problem

Most activity dashboards explain the training that happened, and race predictors estimate outcomes, but they do not adequately connect the athlete's historical training stimulus to actual adaptation, relative weaknesses and the design of the next training block.

Metron should make training decisions more individualised: identify the weakest relevant links, choose an intervention, maintain other qualities, then evaluate whether that intervention worked. Race results are evidence and outcomes; especially outside a race-specific block, an intended physiological adaptation may be the primary success criterion.

## Target user

Initially one experienced, self-coached runner with a Garmin history, periodic races, structured workouts and optional manual physiological assessments. Local-first, personal use. Do not assume a commercial service, team management or multi-athlete infrastructure.

## Questions Metron answers

1. What training stimulus have I delivered, over sessions, weeks, and blocks?
2. Which aspects of my fitness are improving, stable, declining or insufficiently evidenced?
3. How do my capabilities across 3k, 5k, 10k, half marathon and marathon relate to each other and to my goal?
4. Which likely limitations are worth addressing next? What evidence supports them?
5. How should I structure the next block to develop priorities while maintaining other qualities?
6. Did the previous block achieve its intended adaptations?

## Product pillars

- **Training analysis:** volume, intensity, load, session structure, consistency, progression and long-run analysis.
- **Physiological development:** measured and inferred capabilities, longitudinal trends, uncertainty, and targeted assessments.
- **Performance modelling:** achieved and estimated current ability, performance curves, Speed Ladder and goal-relative Speed Gap, durability and marathon-specific conversion.
- **Training intelligence:** evidence-informed priorities and practical interventions, informed by both contemporary research and established coaching principles, with athlete preferences and constraints.
- **Collaboration:** review, question and iterate a proposed training plan within the application, then explicitly approve a version.

## Product principles

- Adaptation is the outcome; stimulus is not evidence of adaptation on its own.
- No universal fitness score that hides the weak links.
- No unquestioned dependence on provider-derived numbers or a single coaching philosophy.
- No false precision: show actual measurements, estimates, limitations and missing evidence.
- The athlete controls objectives, preferences, corrections, zone changes and plan approval. Surface useful observations and reviewable suggestions from existing data first. Ask the athlete for judgement, missing context or approval when it changes the outcome.
- Preserve source data to permit reprocessing as methodology evolves.
- Provide actionable explanations, not just graphs or recommendations without rationale.

## Scope

**Core product direction:** Garmin activity ingestion, manual observations and assessments, training/fitness analysis, performance modelling, block definition/evaluation, advisory recommendations and collaborative planning.

**Not initial scope:** Strava ingestion, other data-provider integrations, daily sleep/HRV/stress monitoring, recovery/readiness scoring, daily prescriptive coaching, injury prediction or diagnosis, multi-user hosting, social features, commercialisation, automatic plan changes.

Manual notes about interruptions, fatigue, illness, race execution or environmental context can still help explain block outcomes; these do not create a wellness monitoring product. Preserve all raw data returned by in-scope ingestion, not a separate wellness ingestion pipeline.

## Success criteria

- Import historical activity data once; develop parsers and metrics repeatedly offline from the archive.
- Correct and annotate training without losing source fidelity.
- Understand a training block beyond total mileage and average pace.
- Compare performance across distances, including current vs goal-implied speed gaps, without misrepresenting mathematical equivalence as a prediction.
- Explain and qualify a likely limitation using traceable evidence, then recommend a feasible priority and maintenance approach.
- Design and revise a block within athlete constraints; preserve the approved plan separately from actual training.
- Compare intended adaptations against subsequent evidence and identify remaining uncertainty.
