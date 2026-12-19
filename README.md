# Metron

Metron is a local-first running performance analytics and adaptive training-planning application. Understand the stimulus delivered, the adaptations achieved, the limiting performance qualities and what to focus on in the next training block.

## Start here

This is the v0.1 design baseline for implementation, consolidated from the project's design discussions on 19 December 2026. It specifies intent and boundaries, not a completed application.

| Document | Purpose |
|---|---|
| [AGENTS.md](AGENTS.md) | Instructions for coding agents working in the repository |
| [Product vision](docs/product-vision.md) | Purpose, users, product boundaries and success criteria |
| [Requirements](docs/requirements.md) | Functional and non-functional scope, with requirement IDs |
| [Architecture](docs/architecture.md) | Stack, service boundaries, local storage and ingestion |
| [Data model](docs/data-model.md) | Canonical entities, relationships, versioning and provenance |
| [Analytics methodology](docs/analytics-methodology.md) | Definitions, candidate calculations, evidence and validation |
| [Recommendation design](docs/recommendation-design.md) | Evidence-informed block recommendations and collaborative refinement |
| [Decisions](docs/decisions.md) | Agreed design decisions and delegated defaults |
| [Implementation plan](docs/implementation-plan.md) | Vertical slices, dependencies and acceptance tests |
| [Open questions](docs/open-questions.md) | Unresolved details to settle during implementation |

## How to use these documents

- Copy the contents of this directory into the existing Metron repository (review any existing README or AGENTS.md before overwriting).
- Keep confirmed decisions stable unless explicitly revised. Record implementation findings as new decisions.
- Proposed formulas, parameter defaults, table names and phase boundaries are starting points; validate them against actual Garmin data and appropriate evidence before declaring them production methods.
- Begin with an end-to-end ingestion and activity-inspection slice. Build and validate analytical capabilities incrementally rather than implementing every feature in parallel.
- These documents deliberately do not specify a finished visual design, a vendor-specific AI service or an autonomous coaching system.

No credentials, private athlete data, or external API access are included.

# Useful Commands

Add a dependency:
```bash
uv add package
```

Add a development dependency:
```bash
uv add --dev package
```

Synchronise environment:
```bash
uv sync
```
Check code:
```bash
uv run ruff check .
```
Format code:
```bash
uv run ruff format .
```
Run tests:
```bash
uv run pytest
```