# AGENTS.md — Metron

## Mission

Build an explainable, local-first running analytics application that supports athlete-controlled training development across blocks. Read [product vision](docs/product-vision.md), [requirements](docs/requirements.md), [architecture](docs/architecture.md) and [decisions](docs/decisions.md) before changing core behaviour.

## Workflow

- Maintain the [project tracker](docs/work-items/README.md) when work starts, changes review stage, becomes blocked or is accepted. Link the deliverable record, keep the board and register consistent and check phase exits against evidence. Record design approval before implementation and athlete acceptance before marking work complete.

- Include a short lettered athlete testing guide with every feature delivery, both in the review record and the handoff. Give the navigation path, action, expected outcome, relevant missing-data case and how to undo any test edits. Distinguish automated checks from athlete sign-off.
- Keep a separate review record in `docs/work-items/` for each deliverable, covering what changed, why, alternatives, checks, limitations and open questions. Stop for athlete review before the next deliverable unless explicitly authorised to batch them.
- Check latest stable releases when selecting or updating tools, frameworks and dependencies. Lock tested versions and document compatibility exceptions.

- Work spec-first. For substantial changes, state the problem, constraints, alternatives, assumptions, acceptance criteria and validation strategy before implementing.
- Use small vertical slices from data through API to UI, backed by tests. Prototype uncertain calculation/ingestion approaches against local archived fixtures before committing to them.
- Maintain implementation notes in `docs/work-items/` for substantial work: problem, design iterations, rejected approaches, assumptions, implementation decisions, evidence, tests, limitations and follow-ups. Do not silently revise agreed product scope.
- Treat [decisions](docs/decisions.md) as the record of agreed product/architecture choices; update it only when a decision is changed or confirmed. Record unresolved choices in [open questions](docs/open-questions.md).
- Prefer simple, maintainable solutions over speculative abstractions. Do not add persistence formats, providers, infrastructure or autonomous agents merely for future possibilities.
- If a calculation is unsettled, make its status and limitations explicit. Do not substitute a plausible-looking formula without checking its definition, assumptions and validation needs.

## Code quality and review

- Apply KISS and Clean Code principles. Prefer small, cohesive functions, descriptive domain names, explicit inputs and clear failure paths. Keep side effects at the boundaries. Explain non-obvious decisions and invariants in comments.
- Apply DRY to knowledge and behaviour. Keep each rule in one place. Extract shared logic when callers need the same behaviour to evolve together. Avoid abstractions based on superficial similarity.
- Follow idiomatic, readable Python in the spirit of Fluent Python. Use standard protocols, context managers, comprehensions and type hints where they clarify intent. Prefer straightforward control flow over clever expressions.
- Test observable behaviour, including important failure paths. In each deliverable record, explain the code structure, relevant coding practices and tricky logic with links to the implementation and tests.
- Keep test suites compact. Aim for full line, branch and function coverage of application code. Exercise normal, extreme and exceptional inputs, including meaningful permutations of compound conditions. Branch coverage alone does not prove those permutations were exercised.
- Use shared fixtures and scoped setup/teardown for isolation. Parameterise cases with descriptive IDs when they share the same behaviour and assertions. Avoid redundant cases and unrelated assertions bundled to lower the test count. Report measured coverage and any unverified gaps separately.

## Frontend and testing conventions

- Use `@/` for imports from frontend/src. Keep TypeScript paths as the source of truth for Vite and Vitest. Relative imports are fine for adjacent files that travel together, such as an isolated mutation fixture.
- Use Tailwind theme tokens and co-locate reusable class recipes in `Component.styles.ts`. Keep component rules scoped, use global rules only for page defaults, and preserve keyboard focus and non-colour feedback.
- Follow the [pace terminology](docs/analytics-methodology.md#pace-terminology) in athlete-facing copy, including chart legends and accessible labels.
- Use labelled axes, units and aligned ticks on standalone plots. Use the shared y-axis scale with evenly spaced round steps. Label zero on signed comparisons and zero-based totals, and use round clock intervals for pace and finish time. Reuse the shared axis styling with light borders, muted tick labels and medium-weight titles. Keep inline table bars and compact distribution bars axis-free when adjacent text already gives exact values. Check narrow layouts and flat series. Use labelled legends and values for charts without axes.
- Put an accessible CalculationInfo popover beside new derived metrics. Explain inputs, units, interpretation and missing data. Keep important limitations visible outside the popover.
- Separate unit, component and integration responsibilities. Use targeted mutation tests on consequential rules to assess assertion quality. Keep them separate from routine coverage checks and report the scope of mutation results.

## Engineering boundaries

- Python backend (FastAPI), React/TypeScript browser frontend, DuckDB persistence, original raw files, Polars for appropriate transforms. Use uv, Ruff and ty; prefer the intended Python 3.15 target if the dependencies support it. Verify versions and compatibility during setup.
- Separate provider-specific ingestion, canonical domain data, deterministic metrics, assessment logic, recommendation generation and presentation.
- Keep original imported bytes immutable. Raw archives and manual records must survive reprocessing. No destructive rebuilds of athlete-owned data.
- Garmin is the only initial external source; future providers are not implemented until needed.
- Distinguish recording, logical session, segment, plan, observation, estimate and recommendation. Never overwrite source data with corrections.
- Explicit units, stable internal identifiers, timezone-aware timestamps, typed schemas and missingness. Null is not zero. Do not double-count a multi-activity session.
- Keep pace and HR zones separate and retain historical zone versions. Calculations use unrounded internal values; round for presentation.
- Use parameterised queries, migrations, deterministic fixture data, and a single write-owning backend process for the local DuckDB database. Keep secrets and personal archives out of Git and logs.

## Analytical integrity

- Keep training stimulus, performance outcomes and physiological measurements conceptually separate. Evidence categories: measured, observed, estimated, inferred.
- Each metric should expose its calculation version, inputs, as-of date/window, relevant zone/model version, confidence factors and limitations.
- Never imply direct VO₂max, economy, threshold or injury-risk measurement from wearable proxies alone.
- Keep useful observed results visible when evidence is incomplete. Label provisional estimates, independent coverage and uncertainty at the point of use. Link source efforts so the athlete can check the numbers and provide corrections. Use explicit unavailable states when a calculation lacks the required inputs. Keep approval explicit.
- Use actual performances, estimated current fitness, mathematical equivalencies and athlete goals as distinct concepts.
- Recommendations must cite or reference evidence and structured analytical output. Avoid arbitrary composite scores presented as physiological truths. A composite load feature must remain optional and transparent.
- Preserve evidence provenance; correlated metrics are not independent confirmations.
- No medical diagnosis, readiness coaching or automated training changes. Acute:chronic workload and progression flags are descriptive only.

## AI planning

- The model may explain findings and draft plans using structured context, configured preferences and sourced coaching principles.
- Computation and validation remain deterministic. The model must not invent workout history or measurements.
- Generate structured proposals, validate constraints, display rationale and alternatives, retain revisions, and require athlete approval before changing the active plan.
- Do not send raw GPS traces, credentials, unnecessary health details or other private data to external models. External model use is opt-in and must be explicitly configured.

## Definition of done

For a change: relevant tests pass; backend types/lint and frontend types/build pass where applicable; data migrations are safe; numerical examples and edge cases are verified; failure/missing-data states are represented correctly; the user-facing behaviour matches the requirement; changes to methods and decisions are documented. Use offline/synthetic fixtures for repeatable tests; never require live Garmin credentials in CI.

When an implementation uncovers a disagreement with these documents, document the discrepancy and choose the least irreversible way forward. Ask before materially changing product boundaries.
