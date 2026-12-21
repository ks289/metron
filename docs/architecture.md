# Architecture

**Status:** v0.1 design baseline. Logical boundaries are intentional; concrete package structure, APIs and dependency versions are proposed and should be confirmed in the first implementation slice.

## Stack

| Layer | Direction |
|---|---|
| Deployment | Local application on the athlete's computer; browser UI; no cloud infrastructure required |
| Backend | Python + FastAPI; typed request/response models |
| Frontend | React + TypeScript; Vite is a proposed development/build tool |
| Analytics | DuckDB SQL and Polars; prefer vectorised operations and simple methods appropriate to actual data volumes |
| Storage | Original files + one persistent DuckDB database |
| Tooling | uv for environments/dependencies; Ruff for lint/format; ty for type-checking; pytest proposed; frontend type-check/lint/test/build |
| Python | 3.15 desired; verify dependency compatibility, use an explicitly agreed compatible version if needed |
| Prototyping | Streamlit or notebooks only if useful for isolated calculations; not a second production frontend |

Garmin access and any AI provider are integration choices to validate, not prerequisites for building offline analytics. Avoid premature multi-service architecture.

## Logical flow

```mermaid
flowchart TD
    G[Garmin activity source] --> I[Ingestion adapter]
    I --> R[Immutable raw archive]
    R --> N[Parser and normalisation]
    N --> DB[(DuckDB)]
    U[Manual annotations / assessments / plans] --> A[Application services]
    A --> DB
    DB --> M[Deterministic metrics and performance models]
    M --> E[Assessment and confidence]
    E --> REC[Recommendation and context assembly]
    K[Coaching knowledge and athlete preferences] --> REC
    REC --> COL[Collaborative proposal and plan refinement]
    COL --> V[Deterministic validation and athlete approval]
    V --> A
    DB <--> API[FastAPI boundary]
    M --> API
    E --> API
    COL --> API
    API <--> UI[React browser UI]
```

The divisions above are modules in one backend, not separate services. Keep analytical algorithms callable independently of API routes or AI prompts. Do not use the provider payload directly as the public API response.

## Raw data and database

A configurable data directory (not in version control):
```text
metron-data/
  raw/
    garmin/
      sha256/<first-two-hex>/<full-sha256>
      ...
  metron.duckdb
  backups/<snapshot-id>/  # independent DB, raw archive and manifest.json
```

[M-003.2](work-items/M-003.2.md) stores unchanged payloads under extensionless names derived from the original bytes. The [v1 DuckDB manifest](work-items/M-003.3.md#implementation-record) links verified raw objects to offline ingestion runs through source artifacts. The [v2 summary](work-items/M-003.4.md#implementation-record) links one recording to FIT content revisions and immutable processing results. Startup checks the schema. Explicit offline commands handle upgrades and archive verification. No parquet layer or separate SQLite application database initially.

DuckDB is the structured store for canonical summaries/streams, manual records, versions and selected analytical results. Treat source-derived and athlete-owned records as separate logical ownership domains. A raw archive cannot reconstruct manual annotations, goals, approved plans or knowledge references. Back up both archive and DB; rebuild only source-derived records.

For local concurrency, prefer one backend process owning writable connections; serialise writes as necessary and validate concurrent reads/writes in the chosen execution model. Do not run multiple independent writers or development workers against the same writable DB. Use [offline snapshots and isolated restore](work-items/M-003.6.md#implementation-record) with matching application, schema and engine versions.

## Ingestion lifecycle

1. Obtain authorised Garmin activity data, through the chosen supported route. Also support offline import from local exports/fixtures.
2. Write exact original bytes to a safe temporary path, verify/checksum, then atomically install archive objects; record manifests only for successfully archived objects. Retain new versions when the provider content changes.
3. Parse summaries, laps, streams and available contextual fields. Preserve provider-specific fields in raw data even if not normalised yet.
4. Validate source IDs, units, timestamps, missing fields and duplicates. Record parse issues rather than discarding data silently.
5. Upsert canonical records transactionally using stable source mapping; record parser version and input hash. Preserve athlete-owned references and overrides.
6. Invalidate/recompute affected derived metrics when input or method changes.
7. Surface import progress, failures, last success and available local coverage.

Initial integration work must verify actual authorised Garmin access, export/sample coverage, terms, rate limits, authentication and file availability. Do not assume particular endpoints, official personal API availability, or undocumented behaviour. If access is delayed, continue with user-provided exports; do not embed credentials or require live API calls in CI. Ongoing sync should use a cursor/checkpoint with overlap/retry and no duplicate records. Defer exact sync mechanism until the integration spike.

## Module structure (proposed)

```text
metron/
  backend/
    pyproject.toml
    src/metron/
      api/
      application/          # use-cases, orchestration
      domain/               # typed canonical models, contracts
      ingestion/garmin/
      persistence/          # DuckDB, migrations, archive, queries
      analytics/
        training/
        physiology/
        performance/
        assessment/
      planning/             # preferences, proposals, validation, evaluation
      knowledge/            # evidence/coaching records and retrieval
    tests/
      unit/
      integration/
      fixtures/
  frontend/
    src/
      features/
      components/
      api/
  docs/
  AGENTS.md
  README.md
```

Adapt to existing repository layout. Prefer an explicit dependency direction: domain and analytics contracts do not depend on HTTP/UI/provider implementation; application services compose ingestion, persistence, analytics and planning. Use adapters/abstractions where a real boundary exists, not for every function.

## API and UI

Proposed resources, to be detailed when each frontend slice is built:

| Domain | API responsibility | UI surface |
|---|---|---|
| Imports | Start/import status/errors, archive coverage | Data source and sync settings |
| Activities/sessions | Search/detail/streams, grouping, corrections and notes | Activity list and workout analysis |
| Training | Summaries, distributions, loads, long-run and block comparisons | Training dashboard and block explorer |
| Performance | Actuals, model estimates, historical curve, ladder and gap | Performance and goal explorer |
| Physiology | Assessments, thresholds, zone proposals, trends/confidence | Physiological profile and assessment entry |
| Planning | Athlete preferences, goals, plan versions, proposals/validation/approval | Block planner and collaborative refinement |

Use typed contracts, pagination/filtering, explicit unit/window/timezone fields, structured validation errors, and clear distinctions between source observations and computed views. For large streams, use bounded date/segment queries and visual downsampling that does not affect calculations. Treat dashboards as consumers of reusable metrics, not as owners of the methodology.

## Execution and persistence policy

- Calculate simple summaries on demand; materialise expensive metrics and important historical assessment/recommendation snapshots where justified. No separate analytical database.
- Cache keys must include source/data revision, requested window, method version and applicable zone/model/config version. Stale results must be clearly marked or invalidated.
- Make imports/reprocessing idempotent. For revised provider data, regenerate only affected derived records; do not silently discard manual segment corrections.
- Schema migrations should be versioned and testable; back up before destructive migrations. Support integrity checks and restore procedures.
- Expose backend via loopback by default, restrict CORS/origin access, and keep local secrets out of the client and repo. Do not put private activity traces in logs or send them to models unnecessarily. No public hosting by default.
- Use stable data contracts and model-independent structured recommendation inputs/outputs. Choose AI integration only after baseline analytics are reliable.

## Validation

Use synthetic fixtures, small consented/scrubbed sample files and archived regression fixtures. Verify raw checksum and re-import behaviour, real parsing against source summary values, database integrity, calculation tests and UI state transitions. Performance targets should be established against real historical datasets, not speculative scale.
