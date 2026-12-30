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
| [Project tracker](docs/work-items/README.md) | Current board, review status, data loads and milestone dependencies |
| [Implementation plan](docs/implementation-plan.md) | Vertical slices, dependencies and acceptance tests |
| [Open questions](docs/open-questions.md) | Unresolved details to settle during implementation |

## Development

The [local connection check](docs/work-items/M-001.3.md) is the first working
browser slice. It checks API responsiveness only. No athlete data is required.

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
uv run --no-sync pytest --cov --cov-report=term-missing
```

For the frontend, run the following from the repository root.

```sh
cd frontend
npm ci
npm run lint
npm run typecheck
npm run coverage
npm run build
```

Installation needs package registry access or populated caches. Subsequent checks
run locally. Keep real exports, credentials and backups outside the checkout.
Storage defaults to `~/metron-data`. Set `METRON_DATA_DIR` to an absolute path
to override it. No database or archive is created by configuration.

### Start Metron locally

From the repository root on macOS or Linux, after the installs above, run

```sh
./start.sh
```

Startup defaults to the existing store at `~/metron-data` and the key
file at `~/garmin-personal-api-key`. Exported paths take precedence. A
normal launch requires a readable key file so it can sync Garmin. Startup
checks for pending migrations and verifies an offline backup before
applying any, then resumes any unfinished routine sync and checks for new
activities.
A Garmin error or outstanding sync work is reported and Metron opens
with its local data. A storage error stops startup. Stop an existing
Metron process before running this command.

Use `./start.sh --offline` to skip Garmin, or
`uv run --locked metron dev` to launch the two processes directly for
development. Initialize a new store separately with `metron storage init`.

Open [Metron](http://127.0.0.1:5173/). The terminal prefixes output with
`[api]` and `[web]`. Ctrl+C stops both services. Set `NO_COLOR=1` for plain text.
If either service exits, the launcher stops the other. Keep ports 8000 and 5173 free.
Restart after Python edits. Vite handles browser changes during development.

For independent debugging use `uv run metron api` and `uv run metron web` in
separate terminals. Check [the API directly](http://127.0.0.1:8000/api/v1/health).
The browser checks once. Use **Retry** after starting or restarting the API.
A Vite proxy error is expected while Python is stopped.

### Targeted mutation checks

Run separately from normal CI at the repository root.

```sh
uv run --locked --group mutation mutmut run --max-children 2
npm --prefix frontend run mutate
```

See [M-001.4](docs/work-items/M-001.4.md) for the targets, code walkthrough,
coverage limits and how to interpret failures.

### Garmin sample collection

Use [$garmin-exports](.agents/skills/garmin-exports/SKILL.md) to request
representative recordings or review local sample coverage. Save untouched
downloads in the external Garmin inbox. See the [M-002 preparation record](docs/work-items/M-002-preparation.md).

### Local storage

For a disposable development store, choose a fresh absolute path outside the
checkout. Its parent must exist. Keep the same environment for both commands.

```sh
export METRON_DATA_DIR="$HOME/metron-dev"
uv run metron storage init
uv run metron dev
```

Without the override, Metron uses `~/metron-data`. Initialisation accepts a
new directory or an owner-only directory (0700) containing at most an
`inbox/` directory. It leaves the inbox alone and refuses an existing database.

[Health](http://127.0.0.1:8000/api/v1/health) checks the API.
[Readiness](http://127.0.0.1:8000/api/v1/ready) checks storage too. If it
returns 503 with `uninitialised`, stop the server, verify the path really is
new, initialise it once and restart. For `in_use`, check for another owner.
For `missing_database`, preserve the directory for recovery. Never delete a
WAL or replace files while the server is running. Use Ctrl+C and let the API
finish active work. See [M-003.1](docs/work-items/M-003.1.md#implementation-record).

### Finding local data on macOS

In Finder press **⌘⇧G** and enter `~/metron-data` or the root selected by
`METRON_DATA_DIR`. Each store has its own independent archive and history.

| Location relative to the root | Contents |
|---|---|
| `raw/garmin/sha256/` | Original ZIP, FIT and JSON bytes. Each extensionless file sits under the first two characters of its content hash. Identical responses can share one file |
| `metron.duckdb` | Activities, laps, samples, selections, import history and the archive manifest |
| `inbox/` | Optional incoming files. This is separate from the managed archive |
| `backups/` | Default location for verified snapshots |

For a particular activity, the DuckDB table `connect_observation` links
`original_id` and `detail_id` to `source_artifact.artifact_id`. Join
`source_artifact.object_id` to `raw_object.object_id` to find the
`relative_path` and `format`. An API original is normally a ZIP with a FIT
member. Inspect a private copy with the appropriate extension. Leave
managed filenames, bytes and permissions unchanged. Originals can contain
GPS tracks, notes and device identifiers.

### Offline activity import

Stop the API. Set `METRON_DATA_DIR` to an absolute path for a private,
initialised current-schema store. Use a fresh development root for experiments.
Review [backup and migration instructions](#offline-storage-maintenance)
before touching an existing store. Import never initialises or upgrades it.

```sh
uv run metron import directory "$EXPORTS" --dry-run
uv run metron import directory "$EXPORTS"
uv run metron import review
```

Use `--recursive` on both directory commands to include subfolders. A dry run
counts candidates by extension only. For explicit input order use
`uv run metron import files "$FIRST" "$SECOND"`. Leave the originals in place.
The first valid recording in an empty store is selected automatically.
The CLI holds unfamiliar FITs for review and recognises repeated FITs across
ZIP wrappers. Exit 2 means unresolved items or individual failures. Exit 1
means a command or storage problem. See the [operator workflow](docs/work-items/M-004.1.md#1-operator-workflow)
for identity, approval and restart commands.

### Garmin Personal API pilot

Stop the API and select a fresh private development store with
`METRON_DATA_DIR`. Initialise it explicitly. The live command reads
`METRON_GARMIN_API_KEY_FILE`, an owner-only file containing your personal
key. Keep the key itself out of shell commands. Use inclusive activity-local
dates in YYYY-MM-DD format. Start with a dry run.

```sh
uv run metron import garmin --from "$START" --to "$END" --dry-run
uv run metron import garmin --from "$START" --to "$END" --confirm-account
uv run metron import review
uv run metron import replay "$BATCH"
```

Use `--confirm-account` for initial binding after checking the chosen root
and key. Subsequent live imports check the bound owner. The dry run only
validates limits. Review and replay are offline. Run review in a private
terminal for field comparisons. For an interrupted batch use
`uv run metron import garmin --resume "$BATCH"`, which can access Garmin.
A new window fetches new evidence. Resume reuses archived responses.
See the [pilot record](docs/work-items/M-004.2.md#implementation-record)
for limits, approval and recovery. Historical loading is a separate step.

### Import history and historical backfill

Stop the API, select the intended root with `METRON_DATA_DIR` and use a
private terminal. Existing v5 and v6 stores need a verified matching-version
backup and explicit migration. The history belongs to the selected store.

```sh
uv run metron import history
uv run metron backfill list
uv run metron backfill status --events
uv run metron backfill verify
uv run metron backfill replay
```

These commands work without Garmin credentials. Status, verify and replay
default to the newest job. Pass a full UUID or unique prefix to select a
specific job. Use `uv run metron import history "$ID"` for the event timeline
of any listed operation. Older stores show migration baselines.

```sh
uv run metron backfill plan --from "$FIRST" --to "$LAST"
uv run metron backfill run --from "$FIRST" --to "$LAST" --stop-after 1
uv run metron backfill resume
uv run metron backfill retry
```

Use inclusive YYYY-MM-DD dates for up to 28 days. Plan is offline.
Run, resume and retry can contact Garmin. Set the key file variable as
above and add `--confirm-account` on first binding. Verify the store
and take a backup before loading. The optional stop demonstrates recovery.
Resume skips verified windows. Retry also revisits incomplete windows.
Omit the ID only when exactly one job is unfinished. If several qualify,
select one with `uv run metron backfill resume "$ID"`. Review missing
originals or held revisions with `uv run metron import review`.

See [the implementation record](docs/work-items/M-004.3.md#implementation-record)
for the real 28-day load, checkpoint rules and limits.

### Full running history

The full plan owns its child jobs. Stop the local API first. The following
inspection commands use local data only. The plan handle is optional for
the single full plan. A unique prefix also works.

```sh
export METRON_DATA_DIR="$HOME/metron-data"
uv run metron backfill full status
uv run metron backfill full status --events
uv run metron backfill full verify
uv run metron backfill full replay
```

Verify checks the raw archive, request ledger, coverage and membership.
Replay also decodes the originals and compares saved values. Use
`uv run metron import history` for local dates and operation IDs. A
verified plan covers its frozen range. It does not fetch subsequent edits.

For an unfinished plan, set `METRON_GARMIN_API_KEY_FILE` to the owner-only
key file and run `uv run metron backfill full resume`. Resume honours
previous attempts and cooldowns. Each invocation permits up to 150
attempts or 15 minutes. Exit 2 can indicate a session limit, a verified
snapshot awaiting continuation or outstanding review. Inspect status
and the reported reason before continuing. Never resume child jobs
individually. Exit 1 requires investigation.

Only when creating the first full plan after a verified baseline,
a backup and a reviewed calibration, the live start command is
`uv run metron backfill full start --from "$FIRST" --to "$LAST" --expected "$ROWS" --baseline "$BASELINE"`.
Supply the reviewed inclusive local dates, estimated row count and the
verified 28-day job handle from the same store. The plan is unique per
store and stores its own range. See [Gate B](docs/work-items/M-004.3b.md#gate-b-implementation)
for evidence and limitations.

### Incremental Garmin sync

Stop the API. Set `METRON_DATA_DIR` to the personal current-schema store with verified
full history. Keep the key file private and set `METRON_GARMIN_API_KEY_FILE`
for live commands. Use the commands below when you want to run sync
separately from the combined startup workflow.

```sh
uv run metron sync plan
uv run metron sync run
uv run metron sync status
uv run metron sync replay
```

Plan, status and replay work offline. Run searches the last seven completed
days of coverage plus any gap through today. Today stays provisional.
For older edits within the approved history use `sync plan --from "$FIRST" --to "$LAST"`
then `sync run` with the same inclusive YYYY-MM-DD dates.

Use `uv run metron sync resume` for a paused or interrupted run. A blocked
run requires investigation before starting a fresh run. Use
`uv run metron sync retry` for a fresh search of unresolved resource dates.
Both commands can contact Garmin. Status, resume and replay accept a
unique sync ID prefix from `uv run metron import history`. Omit it for
the latest status or replay, or the single resumable run. Use
`sync status --events` for individual transitions. Status includes the
current store backlog alongside the recorded run outcome. Exit 2 means
a pause or outstanding work on that run. Exit 1 indicates an error.
Review candidates privately with `uv run metron import review` before any
[approval](docs/work-items/M-004.4.md#implementation-record).

### Browse your activities

Select the existing data root and start the regular local app.

```sh
METRON_DATA_DIR="$HOME/metron-data" uv run --locked metron dev
```

Open [Activities](http://127.0.0.1:5173/). Filters apply as you change
them. Use **Purpose → Unspecified** to find recordings with neither a
suggestion nor a local override. Scroll for more recordings or use
**Load more**. Open a recording
for its summary, laps, heart rate, pace and coverage. Hover or tap the
chart to inspect a point, or tab to it and use the arrow keys.
Charts use 15-second window medians by default to reduce isolated
spikes. The original plotted samples remain available in the table.
Heart rate shows dashed estimates across pauses or gaps bounded by
plotted readings. Pace keeps those breaks open. The app
reads your selected local recordings. The **Local API** page can help
check that the backend responds.

### Review training totals

Open [Training](http://127.0.0.1:5173/training) and switch between
Monday–Sunday weeks and calendar months. Choose **Through** to review
an earlier cutoff. Select a period to open its recordings. Known
subtotals show the number of recordings with a value, while Garmin
discovery counts checked, provisional and unchecked days separately.

### Append notes and override effort

In a recording, open **Edit notes and effort**. Your note appears below
the archived Garmin description. Choose an intended purpose or use the
automatic suggestion. Names follow `11km - Tempo - 01/12/2026`. The
original Garmin title remains in the source details. An optional local
1–10 effort override becomes the displayed effort. The original Garmin codes retain their
source labels. Clear the local effort field to return to the Garmin
display. Save to append a revision. **Revision history** lets you load
an older set of values as a draft.

### Record and compare race results

In **Performance**, choose **Record result** for a standalone race or
time trial. In an activity, choose **Record race or time trial** to
start with a recording link and its local date when available. Choose
a standard race distance or enter a custom distance in metres, then
enter the finish time. Save chip and gun times
separately when both are available. Use **Edit** to correct the result
and **History** to see its previous revisions.

In **Reference comparison**, choose an anchor, any comparable actuals
at the listed distances and an optional target. The equivalent times
use a fixed Riegel exponent of 1.06. The target applies to the current
comparison. Positive pace deficits indicate a slower actual result.

### Review grouped sessions

**Activities** shows each grouped workout as one expandable row. The
nested recordings keep their own detail links and display their roles.
Open the session title for the whole-session and main-effort comparison.
Filters show matching recordings under their group while the parent row
keeps the whole-session totals.
The session RPE comes from the whole treadmill recording for a
treadmill group. A local override takes precedence over the Garmin FIT
rating. Each recording keeps its own rating and original source codes.

**Edit session** lets you change membership or label parts of a
recording from laps or elapsed time. Use **Ungroup session** to
dismiss a group. For other workouts, open an activity and choose
**Build session**. Saved edits and ungroup decisions are local and
versioned.

### Review training intensity

Training defaults to **Current zones** and applies one reference to the
full archive. Each axis uses today's approved settings when available,
or provisional ranges from eligible history with a 120-day half-life.
Choose **Zones at period end** to see the evidence available at that
time. Start with the latest week or month, choose an ending date, or
use **Previous**, **Next** and **Latest**. Weeks end on Sunday and
months end on their last calendar day. An in-progress period includes
recordings only through today.

Open source workouts to compare the underlying dates, pace and heart
rate. Sensitivity columns show how the time split changes across the
provisional boundaries. Metron saves calculated results locally for
reuse across periods and restarts. Changed inputs trigger a fresh
calculation.

Open **Zone settings** from Training to set dated pace and heart-rate
boundaries and an optional marathon-pace band. Review each definition
before approving it. **Suggest starting zones** reviews recent sustained
efforts and possible Garmin matches for saved races. It shows which
threshold evidence is missing, and you can confirm a race recording
without editing its official distance or time. Open **Training intensity** on a recording or
choose **Intensity** beside a week or month. Bars show the share of
classified time. The accompanying tables show seconds, percentages,
and usable coverage for each signal. **Reanalyse with current zones**
applies the approved definitions effective today to the selected data.

### Review achieved training load

**Training** shows the achieved RPE load or TRIMP doughnut for the
selected week or month. Choose **Group by** to see each day’s or
training purpose’s contribution. A grouped treadmill workout uses the
treadmill recording’s purpose. Review coverage alongside the totals. Distance, timer time and
ascent keep their own units. The existing zone view shows pace
exposure. Activity and session detail show their load contributions.

For a grouped treadmill workout, Metron applies the treadmill rating
to all member timer time once. The original recording ratings stay
visible. Open **TRIMP settings** to review sustained peaks and save
known resting and maximum HR with a dated coefficient profile.
Existing activity and RPE totals are available while that profile is
unconfigured.

For a store with verified Garmin history and no saved profile, opt in once
with `METRON_TRIMP_COEFFICIENTS=banister_men ./start.sh` or use
`banister_women` for the other coefficient set. After the first successful
profile sync, use `./start.sh`. Each successful routine activity sync checks
the account and reads configured running HR settings with default-sport
fallback. Training applies the latest Garmin pair as a fixed reference across
the archive. A saved manual revision pauses automatic HR updates and takes
precedence from its effective date. Offline startup retains the saved profile.

### Upgrade the local store to schema v12

Persisted zone previews require schema v12. Stop the backend before
running these commands. Set the path to your personal store if you
keep it elsewhere.

```sh
export METRON_DATA_DIR="$HOME/metron-data"
uv run --locked metron storage backup
uv run --locked metron storage migrate
uv run --locked metron storage verify
uv run --locked metron dev
```

### Reconcile imported recordings

Stop the backend and select the intended store with `METRON_DATA_DIR`.
These commands open DuckDB read-only. No Garmin key is needed. The deep
check uses the existing locked spike group. Install that group before
working offline.

```sh
uv run --locked metron reconcile
uv run --locked --group spike metron reconcile --deep
uv run --locked metron reconcile --from "$FIRST" --to "$LAST"
```

Use inclusive activity-local dates in YYYY-MM-DD form. Bounded runs still
audit the whole archive and trace moves across date boundaries. Add
`--private` in a private terminal for totals, dates and discrepancy handles.
Keep this output out of logs. Exit 0 means the requested local checks
passed, 2 means review is needed and 1 means failure or interruption.
Independent Connect inventory coverage remains unchecked unless compared
separately. See [M-004.5](docs/work-items/M-004.5.md#implementation-record)
for the expected counts and the distinction between a repeated observation
and a selected recording.

### Offline storage maintenance

Stop the backend and check the selected data root first. New stores already
include the current schema. These commands use the same root as the API.

| Command | When to use it |
|---|---|
| `uv run metron storage verify` | Audit the manifest, archive and abandoned staging entries. A clean check exits 0. Discrepancies or an incomplete check exit 1. No repairs are made. |
| `uv run metron storage migrate` | Apply pending migrations to a recognised older store after reviewing the upgrade and backup. A current schema is unchanged. |
| `uv run metron storage migrate --adopt-empty` | Only for a known empty pre-schema Metron database reporting `schema_unidentified`. Confirm by entering the displayed absolute path. Verify any existing archive afterwards. |

For `migration_required` use the ordinary migration command. For
`schema_newer` use a compatible release. For `schema_invalid` stop and
investigate the database and migration package before retrying. Never edit
applied scripts or erase history to force startup. See the
[M-003.3 record](docs/work-items/M-003.3.md#implementation-record).

### Backup and recovery

Stop the backend. Confirm the selected root and run `uv run metron storage verify`.
Resolve any discrepancies before backup. Preserve a suspect store including
its WAL for investigation. Never delete sidecars to force a backup.

```sh
uv run metron storage backup
```

This prints the snapshot ID. The default parent is `backups/` under the
active root. To keep an independent copy on another disk, use
`uv run metron storage backup --destination "/absolute/private/directory"`.
Use an owner-only directory on a trusted encrypted filesystem supporting
Unix permissions, hard links, locking and directory sync. The parent of
that directory must exist. Use absolute paths without symlinks.

For a recovery drill, set SNAPSHOT to the complete snapshot directory
(including the printed ID) and NEW_ROOT to an absent directory outside
the old store. Keep the snapshot directory name unchanged.

```sh
uv run metron storage verify-backup "$SNAPSHOT"
uv run metron storage restore "$SNAPSHOT" --to "$NEW_ROOT"
```

Only after success, select the restored store in the shell that will
start Metron. Check the audit, readiness and expected records before
retiring anything. Restore never switches configuration automatically.

```sh
export METRON_DATA_DIR="$NEW_ROOT"
uv run metron storage verify
uv run metron dev
```

Use the same Metron release and DuckDB version. The v12 reader also
supports v6 through v11 snapshots. After restoring an older snapshot,
explicitly migrate the new copy before application startup. For earlier schemas restore with the
matching environment and review upgrades on a separate copy. On failure preserve partial directories, verify the prior
snapshot and retry into a fresh path. Never remove an incomplete marker
manually. A final sync error can leave complete bytes with uncertain
durability. Reverify before relying on them.

Snapshots contain private data in plaintext. Protect unimported inbox
files, credentials and environment settings separately. Keep at least
two verified generations including one on another encrypted device.
Full history takes year-boundary and final snapshots. Other backups and retention are manual. See [M-003.6](docs/work-items/M-003.6.md#implementation-record).
