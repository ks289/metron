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

## Development

Start with the [implementation records](docs/work-items/README.md). The current
frontend renders a heading for build verification. There is no application server yet.

Use Python 3.15, uv 0.14.0, Node 26.15.1 and npm 12.2.3. Check installed versions
with `uv --version`, `node --version` and `npm --version`. On this Mac,
`brew upgrade node uv` updates the Homebrew tools. Check the results against
[the tested versions](docs/work-items/M-001.1.md). Node's bundled npm may differ.
For a temporary matching Node and npm shell without changing Homebrew, run
`npx --yes --package=node@26.15.1 --package=npm@12.2.3 -c 'zsh -f'`.
Use `exit` to leave it.

From the repository root, install the locked environment including the optional FIT comparison.

```sh
uv sync --locked --group spike
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync ty check
uv run --no-sync pytest
```

For the frontend, run the following from the repository root.

```sh
cd frontend
npm ci
npm run lint
npm run typecheck
npm test
npm run build
```

Installation needs package registry access or populated caches. Subsequent checks
run locally. Keep real exports, credentials and backups outside the checkout.
Storage defaults to `~/metron-data`. Set `METRON_DATA_DIR` to an absolute path
to override it. No database or archive is created by configuration.
