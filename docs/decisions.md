# Decision log

Short ADRs. Status values: **Accepted** (implemented), **Proposed** (direction, not built),
**Open** (needs a decision). Date format: YYYY-MM-DD.

D-001 to D-014 describe the project generator ("factory"), which D-021 removed. They are
kept as history; the code is under the Git tag `factory-final-m4`.

## D-001: Single Python package, data directories at the repo root (Accepted, 2026-11-17)

The context doc proposes `packages/core`, `cli/`, `apps/api`. We use one installable
package, `src/pipecrate/`, with `models/`, `adapters/`, `cli.py` and later `api/`.
`modules/` and `templates/` stay at the repo root as data. One package keeps the CLI and
the API on the same core without inter-package versioning. The boundary is enforced by
`ProjectService`, not by package splits. `apps/web/` (React) will be the only separate
app. The factory root can be overridden with `PIPECRATE_HOME` and `PIPECRATE_MODULES_DIR`.

## D-002: `pipecrate.yaml` shape (Accepted)

- Module keys are module IDs (kebab-case, e.g. `iceberg-catalog`), not camelCase.
- Per-module settings live under `modules.<id>.config` and are validated against that
  module's JSON Schema. Unknown keys are errors.
- Credentials are forbidden. Keys that look like secrets with string values are
  rejected. Secrets go to `.env`, documented by a generated `.env.example`.
- `deployment.bindAddress` defaults to `127.0.0.1`. Every published port binds to it.
- Requested state (spec), resolved and generated state (lock), and observed state
  (`status`) are kept separate.

## D-003: Typed conditions instead of expressions (Accepted)

`requiredWhen: "config.catalog.type == 'iceberg'"` from the context doc is replaced by
`when: {path: <mode|config.x.y>, equals: v}` or `in: [...]`. No `eval` and no expression
language. If richer logic is ever needed, add operators to `Condition`.

## D-004: Capability resolution with explicit implicit-providers (Accepted)

Only modules flagged `implicitProvider: true` may be auto-added, and only when they are
the sole such provider. Everything else must be selected by the user. This keeps "no
hidden heavyweight services" enforceable: a batch-only project cannot gain Kafka unless
a selected module truly needs a capability that only Kafka provides and Kafka opts in.

## D-005: File ownership through lock hashes (Accepted)

`managed` versus `seed` ownership, and SHA-256 hashes in `pipecrate.lock.yaml`, detect
hand edits. Hand-edited managed files are reported as conflicts and never overwritten
without `--force`. The lock has no timestamps, so regeneration is byte-stable.

## D-006: One merged Compose file plus optional override (Accepted)

Module fragments are merged into `deploy/compose/compose.yaml`. That is one file to read
and one `-f` for raw Compose users. We chose this over Compose `include:`, whose
per-file project-directory semantics are easy to get wrong. Each service carries the
label `io.pipecrate.module`. The module's declared `compose.services` must match what
its template renders. Consumers get `depends_on` (`service_healthy` when the provider has
a health check) from resolution edges.

## D-007: Runtime operates on generated state (Accepted)

`ComposeAdapter` reads the lock, so `up` starts exactly what was generated, even if
`pipecrate.yaml` has unapplied edits. `deploy <module>` runs `up --detach --wait
<services>`. Compose starts missing dependencies and leaves unchanged services alone.
`down` never removes volumes unless `--volumes` is given and confirmed.

## D-008: MinIO image source (Resolved 2026-11-17: option 3)

Checked on 2026-11-17: the official `minio/minio` and `minio/mc` images are no longer
available on Docker Hub or Quay. Only third-party rebuilds (e.g. `pgsty/minio`) publish
current tags. Until this is decided, the `minio` module is `experimental` with **no
default image**, and validation fails with an actionable hint. Options:

1. Default to a reviewed third-party build, pinned by digest (supply-chain trust decision).
2. Ship a `Dockerfile` that builds MinIO from a pinned source release (slow first build).
3. Keep the user-supplied image, and add an alternative `object.storage` provider (for
   example SeaweedFS or Garage) as the runnable default. The capability model already
   supports swapping providers.

**Decision:** option 3. `seaweedfs` (Apache-2.0, official images published weekly) is the
stable `object.storage` provider, pinned to `4.52` and runtime-verified. `minio` stays
`experimental` for users who bring their own image. If both are enabled, a consumer of
`object.storage` gets an `ambiguous_provider` error, so the choice is always explicit.

SeaweedFS design notes: one all-in-one container (`weed server -s3`). Credentials are
written from env to a container-private file at start, so they never reach generated
files. Buckets are created inside the container before it reports healthy, so
`up --wait` only returns once they exist. A separate init container was rejected:
`--wait` treats a still-running one-shot container as ready.

## D-009: Trino lakehouse catalog deferred (Accepted)

`trino` ships with only the `tpch` catalog (used for smoke tests, verified by integration
test). `config.lakehouse.enabled: true` declares dependencies on `iceberg.catalog` and
`object.storage`. With no catalog module yet, validation reports `no_provider` instead of
generating a fake config.

## D-010: Exit codes (Accepted)

`0` ok, `1` generic error, `2` validation, `3` unsupported module/target/mode, `4`
missing dependency, `5` runtime failure, `6` cancelled by user.

## D-011: Proposed stack confirmed for the factory (Accepted for core, Proposed for UI)

Python 3.11+, Pydantic v2, Typer, Jinja2 (sandboxed), JSON Schema, PyYAML, uv. FastAPI
and React + Vite remain the plan for Phase 1 UI/API.

## D-012: Local UI/API shape (Accepted, 2026-11-17)

- The FastAPI app lives in the main package (`pipecrate.api`) and serves the built React
  app from `apps/web/dist`. One process, one port (8090, which avoids Trino's 8080).
- ~~Projects live in a single workspace directory.~~ Superseded by D-013.
- CSRF and rebinding defence: local-Host check plus a required custom header. No auth,
  because the server is loopback-only and single-user.
- The UI saves the whole spec (`PUT /spec`). Invalid drafts are allowed and reported;
  unknown modules are refused. Config is stored as a diff from module defaults so
  `pipecrate.yaml` stays small. Trade-off: YAML comments are lost on save.
- Long operations (`up --wait`) are synchronous requests for now. Add background jobs
  and streaming only if real usage needs them.

## D-013: User-chosen project folders and a project registry (Accepted, 2026-11-17)

Users choose the working folder of each project. PipeCrate generates the project into
that folder and remembers it in `~/.pipecrate/projects.yaml` (`id -> path`), so the UI
and CLI (`open`, `projects`, `forget`) can manage it. The registry only holds references:
forgetting a project never deletes files.

- Allowed locations: inside `PIPECRATE_ALLOWED_ROOTS` (default: home), strictly below
  the root, resolved through symlinks, with no hidden components. This bounds what the
  local API can write.
- The browser cannot reveal absolute paths, so the UI browses folders through
  `/api/folders/browse` (folders only, no hidden entries, max 500 entries).
- A non-empty folder needs `adoptExisting: true`. The planner already turns clashing
  files into conflicts, so nothing existing is overwritten.
- Project IDs are unique across registered folders, because the ID is also the Compose
  project name.

## D-014: Postgres as the implicit metadata database (Accepted, 2026-11-17)

`postgres` (`postgres:18.6-alpine`) provides `metadata.db` and is an `implicitProvider`, so
modules that need a metadata database get one without the user selecting it.

- One database per consumer, named after the consumer's module id (dashes become
  underscores). The compose template derives the list from resolution edges, so consumer
  modules declare nothing extra. `config.databases` adds more.
- Databases are created on every start (same pattern as SeaweedFS buckets): the health
  check passes only after they exist, and nothing is ever dropped.
- One admin role (`adminUser`, password `POSTGRES_ADMIN_PASSWORD` in `.env`) for now.
  Per-service least-privilege roles come with access control. Connections over the
  compose network need the password; loopback inside the container is trusted (image
  default).

## D-015: Self-hosted, single-tenant product first (Accepted, 2026-11-23)

PipeCrate ships as software that each business installs and runs itself. One
installation serves one organization. A multi-tenant SaaS is out of scope for now.

- The product is growing past the infrastructure generator. A second layer will let
  non-technical users manage sources, destinations, connections, transformations and
  alerts once the stack is running (Elton-style ELT).
- Consequences:
  - No tenant isolation or billing.
  - Credentials stay on the customer's machine.
  - Google and Meta sources use a customer-owned OAuth client or service account,
    because there is no shared, verified OAuth app.
- Keep data-model and API boundaries clean, so that adding tenants later is an
  extension, not a rewrite.

## D-016: The PipeCrate App ships as source inside its module (Accepted, 2026-11-24)

The operations layer from D-015 is the `pipecrate-runtime` module: a second Python
package (FastAPI, SQLAlchemy, Alembic) with its own React UI, in
`modules/pipecrate-runtime/app/`. This extends D-001, which allowed a single package.

- **Delivery:** a new manifest field, `assets`, copies files verbatim (no templating) into
  the generated project (`deploy/runtime/`). Compose builds the image from them with
  `pull_policy: build`.
  - The generated project still runs with plain Docker Compose: no PipeCrate install, no
    registry, no published image.
  - Cost: the first `up` builds for a few minutes and needs network access to PyPI and
    npm.
  - Publishing a versioned image can replace this later without changing the module's
    contract.
- **Storage:** the `pipecrate_runtime` database in the implicit Postgres (D-014).
  Migrations run on start.
- **Auth:**
  - The first admin is created from `PIPECRATE_ADMIN_PASSWORD`, once.
  - Passwords are hashed with scrypt.
  - Sessions are random tokens stored as SHA-256, sent in an HttpOnly, SameSite=Strict
    cookie.
  - Mutating requests need the `X-PipeCrate-Client` header (same CSRF defence as the
    factory API).
  - Failed sign-ins are throttled.
- **Credentials:** encrypted with Fernet, using a key derived (HKDF) from
  `PIPECRATE_SECRET_KEY`. Losing that secret means re-entering credentials.
- **`.env`:** `up` (CLI and UI) and `scripts/init-env.sh` now append variables that new
  modules add. Existing values are never changed.
- **Wizard:** adds the app to every new project.

## D-017: Destinations: typed, write-only secrets, test on save (Accepted, 2026-11-24)

Each destination type is code in `pipecrate_runtime/destinations/`. A type declares:

- its form fields, which the UI renders;
- a Pydantic model, which rejects unknown keys and gives friendly messages per field;
- a read-only connection test.

The `destinations` table keeps the following:

| Column | Holds |
|---|---|
| `config` | Non-secret settings |
| `secret` | Credentials, encrypted (D-016) |
| `last_test_*` | The last test's time, outcome and message |

How it behaves:

- Secrets are write-only. Views return `hasSecret`, never the value. A blank password on
  update keeps the stored one.
- Saving runs the test and records it, but never blocks on failure, because the server
  may just be down.
- Postgres can be the platform's own database (`platform: true`). Nothing is stored for
  it; credentials come from the runtime's settings at use time.
  - Only databases listed in the postgres module's `config.databases` are offered
    (`RUNTIME_PLATFORM_DATABASES`). The runtime's own metadata database is not among them.
  - Trade-off: it uses the admin role, until roles exist.

## D-018: Data movement with dlt, one worker process per run (Accepted, 2026-11-24)

**Engine:** `dlt` (1.x), using its `sql_database` source and `postgres` destination, runs
inside the app image. There is no Airflow or separate scheduler service.

**Runs:**

- A thread in the web app (`runner.py`) claims queued runs atomically.
- It starts `python -m pipecrate_runtime.worker <id>` for each one, up to
  `maxParallelRuns`.
- The worker records the outcome. The runner stores the log (secrets masked, last 512 KB)
  and fails runs whose worker died silently.
- On startup, runs still marked running are failed as interrupted.
- One active run per connection.

**Isolation:**

- Each connection is the dlt pipeline `pipecrate_connection_<id>`, with an explicit dlt
  schema of the same name.
- Connections sharing a destination schema never collide, and a full reload
  (`refresh="drop_sources"`) drops only that connection's tables.
- dlt state (incremental cursors) lives in the destination and is restored into a
  temporary working directory each run, so the app keeps no local state.

**Sync modes (per table):**

| Mode | dlt write disposition |
|---|---|
| `full` | replace |
| `append` | append, plus incremental on a cursor |
| `merge` | merge on the reflected primary key, plus incremental on a cursor |

Discovery suggests a mode from the primary key and from cursor-like time columns.

**Sources** share one SQLAlchemy engine definition for test, discovery and extraction.

**Privacy:** dlt telemetry is disabled (`RUNTIME__DLTHUB_TELEMETRY=false`).

**Known gaps:** no deletes propagation. Schedules and cancelling came in M4 (D-020).

## D-019: Only sources that need no provider approval (Accepted, 2026-11-25)

PipeCrate is self-hosted (D-015). A source is eligible when the customer can grant
read access to their own data without the provider reviewing the integration or granting
production API access. Before enabling a source, verify setup, the connection test,
discovery, a load to Iceberg, and a repeat run with a customer-controlled account.
Verify credential renewal for sources with expiring tokens.

| Priority | Sources |
|---|---|
| Available | PostgreSQL, MySQL/MariaDB, SQL Server, MongoDB, REST API (generic), CSV Upload and Excel Upload |
| Preview | Google Sheets and GA4 reports (D-028, D-030). Use a customer-owned service account with access to the selected spreadsheet or property. |
| First batch | Files in a shared Google Drive folder. Use a customer-owned service account and grant read access to the selected folder. |
| Next batch | Shopify products using client credentials for a merchant-owned app in the same organization as the store. HubSpot CRM using an account-level Service Key with read scopes. |
| Later | Lark Base using an internal app, and Google Ad Manager for existing publisher networks. Kafka belongs to the streaming milestone. |
| Vietnam backlog | Haravan and KiotViet remain Coming soon. Consider Nhanh.vn, Pancake and GetFly after the international batch. Check KiotViet Retail and F&B separately. |
| Deferred | Facebook Ads and Page Insights until production access without provider review is verified. Skip Google Ads, TikTok Ads, Shopee, TikTok Shop, Amazon Seller and Amazon Ads while their production access requires an application or has no verified self-service route. |

- Google Ads now grants production access to the Google Cloud project. Explorer or higher
  still requires an application. [Google Ads API access levels](https://developers.google.com/google-ads/api/docs/api-policy/access-levels)
- Confirm Shopify order and customer data access before expanding beyond products.
  [Shopify client credentials](https://shopify.dev/docs/apps/build/authentication-authorization/client-credentials-grant)
- HubSpot Service Keys are the setup path for new internal data integrations.
  [HubSpot Service Keys](https://developers.hubspot.com/blog/hubspot-service-keys-the-right-api-credential-for-data-integrations)
- BigQuery, Amazon S3, Google Cloud Storage, Azure Data Lake Storage, Microsoft Fabric Lakehouse, ClickHouse, MySQL/MariaDB and SQL Server are available as destinations (D-031 to D-033).

## D-020: Schedules, cancelling and failure notifications (Accepted, 2026-11-25)

**Schedules** live on the connection as JSON and are evaluated by the app itself. No
Airflow and no cron daemon.

- **Forms:** manual; every N minutes or hours from a fixed list, counted from midnight;
  daily at set times on chosen weekdays; or a five-field cron expression.
- **Model:** every form compiles to cron-like specs with one "next time" algorithm
  (`schedule.py`). Cron parsing is our own code, about 60 lines, rather than a
  dependency.
- **Timezone:** times are wall-clock times in one app-wide timezone (`config.timezone`,
  default `Asia/Ho_Chi_Minh`). The `tzdata` package is bundled.
- **Minimum gap:** runs start at most every 5 minutes.
- **Dispatching:** the runner thread queues due runs on each tick and stores `next_run_at`.
  - After an outage, a missed slot runs once, then the schedule continues from now.
  - A slot that arrives while the connection is still running becomes a `skipped` run,
    recorded at most once per active run.

**Pause** keeps the schedule but stops scheduled runs. Run now still works.

**Cancel:**
- The API marks the run `cancelled` first.
- The runner then sends SIGTERM to the worker's process group, and SIGKILL after 15
  seconds.
- The worker turns SIGTERM into an exception, so temporary files and connections are
  cleaned up. It never overwrites a `cancelled` status.
- Rows already committed stay. dlt's incremental state lives in the destination, so the
  next run continues from there.

**Notifications** go to channels: email (SMTP), Slack (incoming webhook) and Telegram (own
bot). Lark was dropped at the user's request.

- **Shape:** channels reuse the source/destination connector shape (typed fields,
  write-only encrypted secrets, a check on save).
- **Checking without sending:**
  - email signs in to the mail server;
  - Slack posts an empty payload, whose error code proves the webhook exists;
  - Telegram calls `getMe` and `getChat`.
- **Send test message** posts a real message.
- **When to send:** a message goes out only when a connection *starts* failing, and once
  more when it works again, so a frequent schedule cannot flood a chat. Every channel gets
  every connection's messages. Per-connection routing can come later.
- **Delivery:** happens on a background thread. Each channel records its last delivery and
  error.
- **Links:** set `config.publicUrl` and messages link to the run.

## D-021: One platform like Microsoft Fabric; the project generator is removed (Accepted, 2026-11-28)

The work had spread over two products: a factory that generates a Compose project from
chosen modules, and the app that runs inside it. PipeCrate is now one product: a single
installed platform with one UI, in the spirit of Microsoft Fabric, built only on
open-source components.

- **Removed:**
  - the factory: spec, registry, resolver, generator, planner, lockfile, CLI and local
    API;
  - its onboarding wizard (`apps/web`);
  - the module catalog and the project templates.

  Git tags `factory-final` (before M4) and `factory-final-m4` keep them. The user called
  this "for now"; nothing in the new design depends on it.
- **Kept:** the app (M1–M4), moved to the repository root.
  - Its package is renamed from `pipecrate_runtime` to `pipecrate`, and its metadata
    database from `pipecrate_runtime` to `pipecrate`.
  - The credential key-derivation label stays `pipecrate-runtime/...`, so stored
    credentials remain readable.
  - Environment variable names inside the container keep their `RUNTIME_` prefix.
- **Install:** `deploy/compose.yaml` is the whole platform. `deploy/install.sh`:
  - creates `deploy/.env` with generated passwords;
  - appends settings added by later versions;
  - runs `docker compose up --build --wait`.

  User-facing settings are `PIPECRATE_*` variables.
- **Users:** non-technical users get forms (as with Elton); technical users get a SQL
  editor and notebooks on the same data.
- **Licenses:** only OSI-approved licenses. Source-available ones are out, for example
  Redpanda (BSL) and Airbyte's ELv2 parts. MinIO is also avoided: it no longer publishes
  official images.
- **Roadmap:** see architecture.md.
  - F1: lakehouse
  - F2: SQL editor
  - F3: notebooks
  - F4: transformations
  - F5: dashboards

## D-022: The lakehouse: SeaweedFS + Iceberg (Lakekeeper) + Trino (Accepted, 2026-11-28)

**Components**, all OSI-licensed and inside the platform:

| Part | Component | License |
|---|---|---|
| Storage | SeaweedFS 4.52, S3 API, bucket `lakehouse` | Apache-2.0 |
| Iceberg REST catalog | Lakekeeper v0.15.1, metadata in the bundled PostgreSQL | Apache-2.0 |
| SQL engine | Trino 484, catalog `lakehouse` | Apache-2.0 |
| Writing | dlt 1.32 filesystem destination with `table_format="iceberg"` (pyiceberg 0.12) | Apache-2.0 |

**Catalog settings:**
- STS and remote signing are off: SeaweedFS has no STS, and remote signing caused
  intermittent 403s. Engines use the platform's own S3 keys.
- The catalog accepts table locations only under the warehouse prefix
  (`s3://lakehouse/warehouse`), so dlt's `bucket_url` lives there.
- The app bootstraps the catalog and creates the warehouse when needed. This is
  idempotent and runs before each lakehouse load and each destination test.
- The app creates a **Lakehouse** destination on first start, so new users can pick it
  without setting anything up.

**Load modes** (verified in a spike, then in `tests/integration/test_lakehouse.py`):

| Mode | How |
|---|---|
| Replace | dlt replaces the Iceberg table |
| Append | dlt appends, incremental on the cursor |
| Upsert | dlt appends new and changed rows to `_pc_stage_<table>` (incremental). Trino then adds any new columns, merges by primary key keeping the newest cursor value, and empties the staging table |

Rejected alternatives for Upsert:
- **pyiceberg's upsert (dlt's `merge`):** fails as soon as the source adds a column. Its
  scan of older files lacks the new column.
- **Staging with `replace`:** dlt then reads the whole source table every run.

**Full reload:** dlt drops its own tables. The app drops the merge target, then everything
is loaded again.

**Security and resources:**
- None of the lakehouse services publish ports. Lakekeeper and Trino have no sign-in yet,
  so they must stay on the internal network until F2 puts access behind the app.
- Trino's container is limited by `TRINO_MEMORY` (default 2 GB). Its JVM uses 80% of
  that.

## D-023: SQL editor in the app, read-only through Trino access control (Accepted, 2026-11-29)

**Where it lives:** the SQL editor is part of the app (`/api/sql/*`, page `/sql`). It is
not a separate tool, so it shares the app's sign-in.

**Read-only:**
- Editor queries run as the Trino user `pipecrate-reader`. File-based access control
  (`deploy/trino/rules.json`) gives that user read-only access to the `lakehouse` and
  `system` catalogs.
- The app's own work (loads, merges) runs as `pipecrate`, which has full access.
- Any other Trino user is denied, which includes the CLI's default user. Use
  `trino --user pipecrate` for admin work.
- Enforcement is done by Trino rather than by parsing SQL in the app. Parsing misses
  cases such as `EXPLAIN ANALYZE INSERT ...`.
- Trino has no authentication yet, so this protects against mistakes in the editor. It is
  not a security boundary against other containers on the internal network. Only the app
  reaches Trino.

**Limits:**
- 1,000 rows per result; the rest is cancelled.
- 5 minutes per query (Trino's `query_max_execution_time`).
- Text cells are cut at 2,000 characters.
- Values are converted to JSON: decimals and times become strings, bytes become hex.

**Editor:** a plain textarea (Tab indents; Ctrl/⌘+Enter runs the selection or the whole
query). Syntax highlighting can come later, with CodeMirror (MIT).

**Saved queries** are a table in the app's database (name unique, case-insensitive).
CSV export is built in the browser from the rows shown.

## D-024: Notebooks in the app; Python in Jupyter kernels behind the app (Accepted, 2026-11-30)

**Notebooks are built into the app** (`/api/notebooks/*`, pages `/notebooks`), not
JupyterLab. Reasons: one UI and one sign-in for everyone, and a simple page for people who
are not engineers. JupyterLab would be a second tool with its own sign-in and a much
larger interface.

**Cells:** SQL and Python. A notebook is one row in the app's database: its name and its
cells, each with source, type, default schema (SQL) and last output. The page saves
changes about a second after they are made. A save based on an older version is refused
(409), so two tabs cannot silently overwrite each other.

**SQL cells** run exactly like the SQL editor (read-only, 1,000 rows, D-023).

**Python cells** run in Jupyter kernels (ipykernel), started by Jupyter Kernel Gateway in
the `notebooks` container (`deploy/notebooks/`).
- Each user gets one kernel per notebook, started by their first Python cell. Kernels
  idle for an hour are stopped by the gateway; the next cell starts a new one and says
  that the earlier variables are gone. **Restart Python** stops it on request.
- The app talks to the gateway (token `NOTEBOOK_TOKEN`) over the kernel websocket and
  turns the replies into outputs: text, streams, errors, PNG/JPEG/SVG images (shown as
  `<img>`), and tables. Kernel HTML output is not shown, so code cannot inject markup
  into the page. DataFrames and Series use a PipeCrate table format instead
  (first 1,000 rows).
- Up to 4 MB of output per run. Interrupting sends SIGINT to the kernel.
- Installed packages: pandas, NumPy, pyarrow, matplotlib.

**Data access from Python:** the `notebooks` container is on its own Docker network
together with the app only. User code cannot reach PostgreSQL, SeaweedFS, Lakekeeper or
Trino. `sql("...")` sends the query to `POST /api/kernel/sql` with a random token that
the app gave the kernel when it started. The app runs it as the read-only Trino user
(`pipecrate-reader`, D-023) and returns at most 100,000 rows as a DataFrame. Tokens live
in the app's memory; when the app starts it stops all kernels, since their tokens are
gone.

**Known limits:**
- All kernels run as one Unix user in one container, so code in one notebook could
  reach another user's kernel. Give notebook access only to people trusted with the
  data (the platform is single-tenant, D-015).
- Kernels can reach the internet (to install packages with `pip install --user`). They
  cannot write to the lakehouse; writing tables comes with transformations (F4).
- Outputs appear when a cell finishes, not while it runs.
- Files that code writes go to the `notebook-files` volume.

## D-025: Transformations: SQL that writes lakehouse tables (Accepted, 2026-11-30)

**What it is:** a saved `SELECT`, a target table (`schema.table`) and a mode. It is a row in
`transformations`; its runs are rows of the existing `runs` table, which now belong to a
connection **or** a transformation (a CHECK constraint enforces exactly one). History,
cancelling, logs and failure messages therefore work as for connections (D-018, D-020).
Messages read `Transformation "x" failed.`

**Execution:** one worker process per run, like connections. The worker runs the statements
in Trino as `pipecrate` (full access, D-023) with a one-hour limit
(`query_max_execution_time`). Cancelling a run also cancels the query in Trino.

**Modes** (spiked on the real stack: Trino's `CREATE OR REPLACE TABLE` works on Iceberg
through Lakekeeper):

| Mode | Statements |
|---|---|
| Replace | `CREATE OR REPLACE TABLE target AS ...`. Atomic: readers see the old table until the new one is complete |
| Add | `INSERT INTO target ...`; the first run creates the table with `CREATE TABLE AS` |
| Update by key | Result staged in `_pc_stage_<table>`, then `merge_staged` (the upsert of D-022) merges by the key columns. The result must have one row per key: this is checked first, with a message, because Trino's own error is cryptic. The staging table is dropped afterwards |

**Safety:**
- The user's query is always wrapped as `SELECT * FROM (<query>)` inside a statement that
  PipeCrate builds. A trailing `;` is removed; a second statement is a syntax error. The
  closing parenthesis is on its own line so that a `-- comment` on the last line cannot
  swallow it.
- A transformation can only write its own target table. The target schema must not be one
  that a lakehouse destination loads into (connections write there), nor
  `information_schema`, and each target table belongs to one transformation (unique
  constraint).
- Positions in Trino errors are shifted so that "line 2" means line 2 of the user's query.

**When it runs:**
- Run now, or a schedule with the rules of D-020 (same scheduler; a slot that comes while a
  run is active is recorded as skipped).
- **After a connection:** `after_connection_id`. When a run of that connection succeeds,
  the transformation is queued with trigger `connection`. At most one queued run is kept,
  so several quick loads give one run; a run already in progress does not count, because it
  may have read the data before the new load. A paused transformation does not follow.
  Only connections trigger transformations. Chains of transformations (a DAG) are not part
  of F4.

**Preview** is the SQL editor's endpoint (read-only user, 100 rows), so a query cannot
change anything while it is being tried.

**Not in F4:** incremental models (every run executes the whole query), dependencies between
transformations, data tests, and table names without their schema (queries name tables as
`schema.table`).

**Known limits:**
- Add mode needs the query's columns to match the existing table; Trino's error says
  what differs. Update by key adds new columns to the target but never removes any.
- Rows that disappear from the query are not deleted from the target by Update by key; use
  Replace for that.
- Replace overwrites a table of the same name even if something else created it. Targets
  are limited to schemas that connections do not use, which keeps loaded data safe.

## D-026: Dashboards built into the app, not Apache Superset (Accepted, 2026-11-30)

**Decision:** dashboards are part of the app (`/api/dashboards`, pages `/dashboards`). This
replaces the Superset plan of D-021. The user chose it on 2026-11-30 for the same reasons as
D-024: one UI and one sign-in, simple forms for people who do not write code, and no extra
service (Superset would add about 1.5 to 2 GB of memory next to Trino and the notebooks).
Superset can still come later as an option for power users.

**Model:** a dashboard is a named page of tiles (`dashboards`, `dashboard_tiles`). A tile has:
- a **source**: a table described by a form (x column, optional date grouping, optional
  split column, up to six values such as sum of a column), or SQL written by hand;
- a **viz**: bar, line, area, pie, table, number (KPI) or text;
- a width (a quarter, third, half, two thirds or all of a 12-column grid) and a position.

**Queries:**
- Form sources become SQL in `charts.py`. Only quoted identifiers and two checked words (the
  date grouping and the calculation) are written into it.
- Every query runs as the read-only Trino user (D-023), at most 5,000 rows.
- The editor previews with `POST /api/tiles/preview`, which caches nothing.

**Cache:** the last result of each tile is stored (`tile_results`). It is used for 15 minutes,
unless the tile's query changed. Every successful connection or transformation run clears all
cached results, since new data may have arrived. Simple and always correct; a per-table cache
is possible later.

**Charts:** Apache ECharts (Apache-2.0), loaded only when a page shows a chart.
- The categorical palette is the validated eight-hue set (light and dark steps) from the
  dataviz method, in a fixed order. More than eight groups fold into "Other"; pies keep five
  slices plus "Other".
- One value axis only. Bars are at most 24px wide with rounded data ends. Lines are 2px;
  areas are a 10% wash. Legends appear from two series up.
- Three light-mode hues are below 3:1 contrast with white. Every chart therefore has a
  table view (the table button on the tile).

**Not in F5:** filters shared by the whole dashboard, drag-and-drop layout (tiles move with
arrows), sharing outside the app, and scheduled reports.

## D-027: Users and roles: Admin, Editor, Viewer (Accepted, 2026-11-30)

**Roles** (`users.role`, migration 0009; former admins became `admin`). Each role can do
everything the ones before it can:

| | Viewer | Editor | Admin |
|---|:-:|:-:|:-:|
| View dashboards | ✓ | ✓ | ✓ |
| Create and edit dashboards | | ✓ | ✓ |
| Connections, transformations, runs, SQL, notebooks | | ✓ | ✓ |
| Read sources and destinations (to build connections; secrets are never sent) | | ✓ | ✓ |
| Change sources and destinations, notification channels, users | | | ✓ |

**Enforcement** is in the API, per router: `deps.require(read, write)` checks the role for
GET requests and for changes. The UI hides what a role cannot use, but does not grant
anything.

**Accounts:**
- An admin adds a user with a role. The app makes a temporary password, shown to the admin
  once, to pass on.
- Until the user replaces it, every API except me, change password and sign out answers 403
  (`password_change_required`). The UI shows only the password form.
- Changing a role, resetting a password or deleting a user signs that user out everywhere
  and stops their notebook kernels, so a kernel never keeps rights its user lost.
- There is always one admin: the last one cannot be demoted or deleted, and nobody deletes
  their own account.

**Later:** sign-in through the company's identity provider (the app as an OIDC client for
Google or Microsoft; Keycloak optional), and per-table data access through Trino file-based
access control with each user's own identity. The matrix may change as customers use it.

## D-028: Spreadsheet-like sources: Google Sheets, Excel and CSV (Accepted, 2026-11-30; revised the same day)

**Shared model** (`sources/snapshot.py`): a source lists its tabs and returns a tab's cells
as text; each tab is a table, read whole on every run.
- Per table, set in the connection: **Replace** or **Update by key** (merge on chosen key
  columns, no cursor; each key must appear once), a **start cell** for the header
  (discovery suggests the first row with text), and **values**: text as is, or numbers
  and dates detected per column with dates read day first or month first. ISO dates are
  always understood, and all-digit codes with leading zeros (`001`) stay text.
- Header names are made SQL-safe ("Mã đơn" becomes `ma_don`); repeated names are refused.
  A value in a column without a header is an error, not lost data. At most 100,000 rows
  and 256 columns.
- The connection stores `key` and `options` (`startCell`, `types`, `dates`) only for these
  tables; database tables keep `{name, mode, cursor}`.

**Google Sheets:**
- The source holds only the customer's service account key, pasted or as a file, so one
  key serves every spreadsheet shared with it. Saving signs in and shows the email to
  share spreadsheets with.
- A connection names the spreadsheet by its URL (stored as the connection's schema,
  normalised to the ID), and its tabs are listed. This mirrors how Elton and similar
  tools set it up, and fits D-019 (no review by Google).
- Values are read unformatted (numbers as numbers), and dates as displayed.
- Safety: Google's token endpoint is always used (never the one in the key file);
  read-only scope; timeouts; no redirects; 5 MiB per response; the private key is masked.
- Still a preview behind `PIPECRATE_GOOGLE_SHEETS_ENABLED` until verified with a real
  shared spreadsheet.

**CSV Upload and Excel:**
- Each is one uploaded file, stored encrypted. A replacement is checked before the saved
  file changes, and errors name rows, never cell values.
- CSV is one table (`data`), UTF-8 up to 5 MiB, and its rows must match the header.
- Excel: every sheet is a table.

## D-029: SQL Server, MongoDB, a generic REST API and Excel as sources (Accepted, 2026-11-30)

The first batch that can be verified end to end without a provider account.

| Source | How | Licence of what we ship |
|---|---|---|
| SQL Server 2016+, Azure SQL | The SQL source base (D-018) with `mssql+pymssql`; encryption off/request/require; connections opened read-only; role schemas (`db_*`) hidden | pymssql LGPL-2.1 (FreeTDS bundled) |
| MongoDB 4.4+, Atlas | A connection string kept like a password, one database. Collections are tables; columns from a 200-document sample; `_id` is the key. The cursor is pushed into the query (`$gte` the last value, dlt drops what it already has), so incremental runs read only changes. BSON values become plain ones (ObjectId as text, Decimal128 as decimal); nested values are JSON columns | pymongo Apache-2.0, dnspython ISC |
| REST API | dlt's REST API source: base URL, auth (bearer, API key in a header or the query, basic), endpoints as `name: /path` lines, an optional records path; records and paging are detected. Every run reads all pages; Append and Upsert filter by the cursor on our side; Upsert uses `id` as the key. Nested values are JSON columns | dlt Apache-2.0 |
| Excel Upload | A spreadsheet-like source (D-028) for `.xlsx` up to 5 MiB, sent as base64 and stored encrypted; every sheet is a table. The archive's unpacked size is checked before opening (100 MiB, 2,000 parts) | openpyxl MIT |

**Notes:**
- File fields carry an `encoding` (text or base64), and a `textarea` field kind exists for
  multi-line settings.
- MongoDB's server is SSPL and SQL Server's image needs Microsoft's EULA: both are used
  only as containers in tests, never shipped.
- The REST API source is also the base for API sources with a fixed setup (Shopify,
  HubSpot, KiotViet, Haravan): each becomes a preset of base URL, auth and endpoints.
- Like the database test, the REST API test reaches whatever address an admin enters.

## D-030: Google Analytics 4 reports (Accepted, 2026-11-30)

**Setup:**
- The source holds only the customer's service account key. Elton signs in with Google
  OAuth instead; a self-hosted install would need its own Google-verified OAuth app (or
  7-day tokens in testing mode), so OAuth can come later as an option for Workspace
  customers ("Internal" apps).
- A connection chooses the GA4 property from the ones the service account can read (Admin
  API `accountSummaries`; when that API is off, the numeric ID is typed in). It is stored
  as the connection's schema.
- Per report, the connection sets the first day to load (default: the last 365 days).
- Tables are ready-made daily reports of the Analytics Data API (`runReport`):

| Table | Dimensions (the key) | Metrics |
|---|---|---|
| daily_overview | date | sessions, users, new and active users, page views, engaged sessions, engagement rate, average session duration, key events, revenue |
| traffic_sources | date, source, medium, campaign | sessions, users, new users, engaged sessions, key events, revenue |
| pages | date, page path, page title | page views, users, engagement time |
| events | date, event name | event count, users |
| devices | date, device category, operating system, browser | sessions, users |
| locations | date, country, region, city | sessions, users |

**Reading:**
- The service account must be a Viewer of the property, with the Analytics Data API enabled.
  It signs in with the read-only Analytics scope, through the shared Google module
  (`sources/google.py`, with the same safety as Sheets).
- `date` is the cursor. GA4 keeps processing the last day or two, so the source declares
  `cursor_lag = 2`. The worker gives it to dlt's incremental (`lag`, in days), each run
  reads again from two days before the last loaded date, and Upsert replaces those rows.
- Pages of 50,000 rows, at most 2,000,000 rows per report and run. Integer metrics are
  `bigint`; rates, durations and revenue are `double`.
- Calls go straight to the REST API with google-auth: no new dependency.

**Custom reports:** a table name, up to 8 dimensions besides `date` and 1 to 10 metrics,
chosen from the property's own fields (`metadata`, including custom dimensions). Saving the
connection asks GA4 (`checkCompatibility`) whether they can be reported together, so a bad
combination fails at setup, not at the first run. Their metrics are typed from GA4's
answer (whole numbers as `bigint`).

Table options are now declared per source (`table_options`): spreadsheets take startCell,
types and dates; GA4 takes startDate, dimensions and metrics. Others are refused.

**Still a preview**, offered with Google Sheets behind `PIPECRATE_GOOGLE_SHEETS_ENABLED`,
until verified with a real property.

## D-031: ClickHouse and MySQL/MariaDB destinations (Accepted, 2026-12-01)

Both open source, common with customers, and loaded through dlt (no code of our own on
the load path). Verified end to end against real servers in containers.

**ClickHouse** (`dlt[clickhouse]`):
- Self-hosted or ClickHouse Cloud; TLS on by default (ports 9440 native, 8443 HTTP). dlt
  runs statements over the native protocol and inserts over HTTP: both ports are needed.
- Tables land directly in the chosen database: dlt's dataset is left empty, so there is no
  `dataset___table` prefix. Staging tables are `_staging__<table>` in the same database.
- MergeTree ordered by the primary key; Upsert is dlt's delete-insert with lightweight
  deletes. A sort key cannot be nullable, so key columns are declared NOT NULL and
  spreadsheets refuse rows with an empty key cell (with the row number).
- Test: sign in over HTTP, create and drop a Memory table, then reach the native port.

**MySQL 8 / MariaDB 10.6+** (dlt's SQLAlchemy destination with PyMySQL, already used by
the MySQL source):
- A MySQL schema is a database: tables land in the chosen one, and Upsert stages rows in a
  second database (default `<database>_staging`). Both are created by the customer, as
  for BigQuery datasets; the user needs all privileges on both.
- TLS `require` by default, without certificate verification (no CA configured), as for
  the MySQL source.
- Test: create and drop a small table in both databases (proves they exist and are
  writable).

Both support Replace, Append and Upsert.

## D-032: SQL Server as a destination, through pymssql (Accepted, 2026-12-01)

- dlt's own `mssql` destination needs Microsoft's ODBC Driver 18: proprietary, installed
  under its EULA, and it would ship inside the PipeCrate image. Instead, SQL Server 2016+
  and Azure SQL load through dlt's SQLAlchemy destination with pymssql (FreeTDS, LGPL-2.1),
  the driver the SQL Server source already uses. Chosen by the user on 2026-12-01.
- Tables land in a schema of the chosen database (default `raw`); Upsert stages rows in
  `<schema>_staging` of the same database. Text is `nvarchar(max)`, so Vietnamese text is
  kept. Encryption: disable, request or require (default; Azure SQL needs it), without
  certificate verification, as for the source.
- Test (read-only): sign in, then `HAS_PERMS_BY_NAME` for CREATE TABLE and, per schema,
  ALTER on it or CREATE SCHEMA when it does not exist yet.
- **Tests:** the user accepted the SQL Server Developer EULA for test containers only
  (`ACCEPT_EULA=Y` in `tests/integration/test_sqlserver.py`); the image is never shipped.
  The test also verifies the SQL Server source (D-029) against a real server for the first
  time: incremental Upsert into the lakehouse and into SQL Server, Vietnamese text and
  decimals included. On Apple silicon the image runs under amd64 emulation.

## D-033: Google Cloud Storage, Azure Data Lake Storage and Fabric Lakehouse (Accepted, 2026-12-01)

All three go through dlt's filesystem destination, with open-source libraries only
(`gcsfs`, `adlfs`, `azure-identity`, `deltalake`/delta-rs).

- **Google Cloud Storage:** Parquet, Replace and Append, like S3. The service account key
  of the Google sources; the project comes from the key's address
  (`name@project.iam.gserviceaccount.com`). Test: list the folder (Storage JSON API through
  `sources/google.py`, with its timeouts and response cap).
- **Azure Data Lake Storage Gen2 / Blob:** Parquet, Replace and Append. Account key or an
  Entra ID service principal (Storage Blob Data Contributor). Switching sign-in drops the
  other secret. Test: list one blob under the folder.
- **Microsoft Fabric Lakehouse:** Delta tables (`table_format = "delta"`, passed by the
  worker) written to `abfss://<workspace>@onelake.dfs.fabric.microsoft.com/<lakehouse>/
  Tables/<schema>/`, where Fabric registers them as Lakehouse tables. Replace, Append and
  Upsert (Delta merge on the primary key). Service principal only (Fabric has no keys);
  files through OneLake's Blob endpoint (adlfs), Delta through delta-rs. dlt's state lives
  in `_dlt_*` folders next to the tables, which Fabric shows as Unidentified.
- **Not done:** the Fabric Warehouse and Azure Synapse. dlt loads them through
  Microsoft's ODBC driver (see D-032), and `pymssql` cannot sign in with Entra ID.

**Verified:** ADLS against Azurite (sign-in, wrong key, missing container, Replace and
Append); Delta Replace and Upsert on local storage; Fabric settings up to Entra ID sign-in
(a wrong tenant is reported as such). Not yet verified against real GCS, Azure or Fabric
accounts: the user will check with theirs (GCS with the existing service account; Fabric
with a trial capacity and a service principal).

## D-034: The guide beside the form, and errors that name the step (Accepted, 2026-12-01)

**Context:** people setting up GA4 got one message for two causes ("share the property, and
enable the API"), and had to switch between the Docs page and the form.

**Decision:**
- The guide lives in `docs/guide/*.md`, joined in name order; `## ` is a chapter, `### ` a
  section. Headings may name their anchor with `{#id}`. Connector sections are
  `{#source-<type>}`, `{#destination-<type>}` and `{#channel-<type>}`; a form field's
  `doc` names the heading that explains how to get its value. A test checks that every
  connector, field `doc` and guide link has its heading.
- **Setup guide** on source, destination, notification and connection forms opens that
  section in a panel to the right of the page (non-modal; the page narrows, or the panel
  overlays below 1100 px). Links inside it open in the panel, with Back. The panel and the
  Markdown renderer load on first use.
- GitHub-style alerts (`> [!IMPORTANT]`, `[!WARNING]`, `[!TIP]`, `[!NOTE]`) render as
  coloured callouts for the steps people miss.
- Google errors: a 403 whose ErrorInfo reason is `SERVICE_DISABLED` names the API and the
  key's project, with a link to enable it; only the service name is read from Google's
  response. The GA4 test lists the properties shared with the key and reads one report, so
  a missing share or a turned-off API shows when the source is saved.

## D-035: Apache-2.0 license (Accepted, 2026-12-04)

PipeCrate is released under the Apache License 2.0 (`LICENSE` at the repository root),
an OSI-approved license with an explicit patent grant. Connector logos stay the property
of their owners and are used only to name the service.

## D-036: A code editor for SQL and Python (Accepted, 2026-12-04)

The SQL page, notebook cells, transformations and SQL dashboard tiles use **CodeMirror 6**
(MIT) instead of a plain text box: syntax colours, line numbers, table and column
suggestions from the explorer, search, and comment toggling.
- **SQL formatting:** `sql-formatter` (MIT) with its Trino dialect, in the browser, loaded
  only when **Format** is pressed.
- **Python formatting:** `ruff format` (MIT), run by the app on the cell's code alone
  (`POST /api/notebooks/format`): isolated settings, 5 s and 200,000-character limits.
- **Several statements:** the editor splits SQL on `;` outside strings, quoted names and
  comments. Ctrl+Enter runs the statement under the cursor; an error's line and column
  are mapped back to the editor.
- The editor is a separate chunk loaded on first use, so other pages do not download it.

## D-037: Page addresses are paths, not #fragments (Accepted, 2026-12-04)

Pages have plain addresses (`/connections/5`, `/docs/sources/source-postgres`) instead of
`/#/connections/5`.
- The server answers every path that is not under `/api/` and not a built file with
  `index.html`; an unknown `/api/...` path is a JSON 404.
- `web/src/router.ts` keeps the page shown, changes it with the History API, and opens
  in-app links without a reload (not links with a target, downloads, files or `/api/`).
  A page can correct its address without being rebuilt (`setAddress`), e.g. `/sql` to
  `/sql/7` after saving.
- Old `/#/...` addresses, such as links in earlier notifications, are rewritten to the
  path on load. Notification links now use the path form.

## D-038: Pages for long lists (Accepted, 2026-12-04)

- **Run history** grows without limit, so the server pages it: `GET /api/runs/page` takes
  `offset`, `limit` (at most 200) and the filters (search, type, started by, status), and
  returns the page, the total and the count per status for the status chips.
- **Other lists** (sources, destinations, notifications, connections, transformations,
  notebooks, dashboards, users) stay small and are loaded whole; the browser cuts them
  into pages after search and filters. The pager hides itself when a list fits one short
  page.
- **Result grids** (SQL, notebook tables, previews) page their at most 1,000 rows, 100 per
  page; dashboard tiles do not. CSV downloads take every row, not only the page.
- Page sizes are remembered per list in the browser.

## D-039: The app's own dropdown instead of <select> (Accepted, 2026-12-04)

Every dropdown is `web/src/Select.tsx`: a button styled like a field, and a list drawn over
the page (in light and dark mode), with a check on the chosen option, option icons and
hints (a source's type, a column's type), groups, disabled options, and a search box for
lists of 12 options or more. It follows the WAI-ARIA combobox pattern: arrows, Home/End,
Enter or Space, Escape, Tab, and typing jumps to an option. The list is placed with fixed
positioning from the button and opens upwards near the bottom of the window, so cards and
tables with hidden overflow do not cut it off. A native `<select>` was dropped because its
open list is drawn by the operating system and cannot follow the app's style.

## D-040: Two long-lived branches, CI on every pull request (Accepted, 2026-12-04)

- **Branches:** `main` (releasable, what people install) and `dev` (integration, the
  default branch). Work goes through short `feature/`, `fix/`, `docs/`, `chore/` branches
  into `dev` (squash), releases from `dev` into `main` (merge commit, so the two keep the
  same history), hotfixes from `main` and back into `dev`. Linear history is not required
  on `main`, because releases are merge commits.
- **CI** (`.github/workflows/ci.yml`) on pull requests into and pushes to `dev` and `main`:
  `uv sync --locked`, `ruff check`, unit tests; `npm ci`, type check and build; both images
  built with Buildx (GitHub Actions cache) and `docker compose config`. A final **CI ok**
  job fails when any job did not pass; it is the one required check, so adding a job does
  not need a settings change. Actions are pinned to commit SHAs; the token is read-only.
- **Integration tests** (Docker, whole stack) run by hand (`integration.yml`), e.g. before a
  release: they take long and need many containers.
- **Protection:** both branches need a pull request, the **CI ok** check and resolved
  conversations, and cannot be force-pushed or deleted. `main` also needs the branch up to
  date, and its rules apply to admins. No approval count is required while there is one
  maintainer (GitHub does not let authors approve their own pull requests); raise it when
  others join. Merged branches are deleted.
- **Formatting:** `ruff format` is not enforced yet; adopting it is one large reformatting
  commit, to do on its own.

## D-041: Lakehouse upkeep after each run, not a nightly job (Accepted, 2026-12-04)

Every load adds data files and a snapshot to each Iceberg table it writes. A table loaded
every 15 minutes would gather thousands of small files and snapshots, so queries slow down
and storage keeps every old version.

- **When:** after a connection or transformation run writes its lakehouse tables, the
  worker checks each of them (`maintenance.py`). Only those tables: a table nobody writes
  gains nothing, and a connection or transformation never runs twice at once, so upkeep
  never races a load of the same table. No new run kind, schedule or table was needed.
- **What:** one metadata query per table. `optimize` when 20 or more files are under
  32 MB; `expire_snapshots` and `remove_orphan_files` once a snapshot is a day past the
  retention, so about once a day per table.
- **Retention:** `PIPECRATE_LAKEHOUSE_RETENTION_DAYS`, 7 to 365 days (default 7). Trino
  refuses less than 7 days unless its minimum is lowered, which would also shorten the
  safety margin for files a load is still writing.
- **Failure:** upkeep never fails a run, because the data is already loaded. A warning goes
  to the run's log and the next run tries again. Cancelling stops the statement in Trino.
- **Not covered:** tables written from notebooks, and tables of other destinations. dlt's
  own state files under the warehouse prefix are small and not Iceberg tables.

## Open risks and questions

| Topic | Status / next action |
|---|---|
| Lakehouse access | Lakekeeper and Trino run without authentication on the internal network. Add access control before exposing either (F2 and later). |
| pyiceberg upsert | Revisit dlt's native Iceberg merge when pyiceberg handles added columns; Trino MERGE works meanwhile (D-022). |
| Notebook isolation | Kernels share one container and Unix user (D-024). Per-user containers or separate users if notebooks open up to less trusted people. |
| Transformation schemas | The check that a transformation does not write into a schema that connections load into happens when it is saved. Pointing a lakehouse destination at a transformation's schema later is not blocked. |
| Transformation order | Transformations that read each other's tables have no ordering. Schedule them apart, or make one follow its connection. A DAG comes later. |
| Resource pressure | Trino and the notebook kernels are heavy. Measure memory before choosing defaults; document the minimum machine. |
| Connector logos | `web/public/connector-logos`: Haravan and KiotViet are icons from their websites, and S3 uses the AWS icon set with its own terms. Check or replace them before a public release (see NOTICE.txt there). |
| Dashboard cache | Any successful run clears every tile's cached result. Fine for small installs; clear per table if many dashboards make Trino busy. |
