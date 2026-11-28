# PipeCrate architecture and MVP plan

Audience: contributors and coding agents. Product requirements are in
[PIPECRATE_PROJECT_CONTEXT.md](PIPECRATE_PROJECT_CONTEXT.md); decisions and open risks
are in [decisions.md](decisions.md).

## 1. Shape of the system

PipeCrate is two separate things:

1. **The factory** (this repository): a local tool that turns a declarative spec into a
   project, and operates that project.
2. **The generated project**: a standalone repository (Compose file, scripts, docs) that
   runs with plain Docker Compose, with or without PipeCrate installed.

```text
 CLI        ─┐
 Web UI/API ─┴─> ProjectService ──> load_spec ──> validate ──> resolve ──> Registry
   (Phase 1)            │                                                 (modules/*)
                        ├──> plan (render_project + diff vs disk/lock) ──> apply
                        └──> ComposeAdapter (reads the lock, runs docker compose)
```

Every interface goes through `ProjectService`. The core is pure where it can be:
`resolve`, `validate` and `render_project` do no I/O beyond reading the module catalog
and templates. That makes them cheap to unit-test and safe to call for previews.

## 2. Code map

| Path | Responsibility |
|---|---|
| `src/pipecrate/models/` | Pydantic contracts: `ProjectSpec` (pipecrate.yaml), `ModuleManifest` (module.yaml), typed `Condition` |
| `src/pipecrate/registry.py` | Loads and validates `modules/*/module.yaml`, config schemas, defaults |
| `src/pipecrate/resolver.py` | Capability-based dependency resolution, implicit providers, conflicts, cycles, start order |
| `src/pipecrate/validator.py` | Spec loading, JSON-Schema config validation, plaintext-secret and port checks |
| `src/pipecrate/generator.py` | Renders the full desired file set (Jinja2, sandboxed, strict) and the merged Compose file |
| `src/pipecrate/planner.py` | Diffs desired files against disk and the lock; applies changes under ownership rules |
| `src/pipecrate/lockfile.py` | `pipecrate.lock.yaml`: resolved modules, edges, file hashes (deterministic) |
| `src/pipecrate/adapters/` | `DeploymentAdapter` protocol; `ComposeAdapter` (validate/up/down/status/logs) |
| `src/pipecrate/service.py` | `ProjectService` facade shared by CLI and API |
| `src/pipecrate/cli.py` | Typer CLI (`pipecrate ui` starts the API and UI) |
| `src/pipecrate/projects.py` | `ProjectRegistry`: user-chosen project folders, path validation, `~/.pipecrate/projects.yaml` |
| `src/pipecrate/api/` | FastAPI local API (`app.py`) and folder browser for the location picker (`folders.py`) |
| `src/pipecrate/reporting.py` | JSON views shared by the API and `--json` CLI output |
| `apps/web/` | React + Vite UI (built to `apps/web/dist`, served by the API) |
| `src/pipecrate/envfile.py` | Creates or completes a project's `.env` (new modules' generated secrets) |
| `modules/<id>/` | Module data: manifest, schema, defaults, templates, docs |
| `modules/pipecrate-runtime/app/` | The PipeCrate App (second package, D-016): FastAPI + SQLAlchemy/Alembic API in `src/pipecrate_runtime`, React UI in `web/`, `Dockerfile` |
| `templates/project-base/` | Files every generated project gets (scripts, docs, Makefile) |
| `tests/core/`, `tests/golden/`, `tests/integration/` | Unit, golden-file, and Docker tests |

## 3. Core flows

**validate** (read-only): parse `pipecrate.yaml`, then resolve. For each enabled module,
merge `defaults.yaml` with the user config, check mode, target and maturity, and resolve
each active dependency to a provider. Then validate each merged config against the
module's JSON Schema, reject plaintext secrets, and detect host-port collisions.

**plan** (read-only): render every file, then classify each one against disk and the
previous lock: `create`, `update`, `unchanged`, `user-owned`, `conflict`, `delete`,
`keep`. Module-level changes (`added`, `removed`, `changed`) come from comparing lock
entries (version, mode, config hash).

**generate**: apply the plan. Files are written atomically and the lock is written last.
Running containers are never touched.

**up / deploy / down / status / logs**: `ComposeAdapter` reads the *lock*, not the spec.
So it operates on what was actually generated. Module names are validated against the
lock before any argv is built, and no shell strings are executed.

### Local API security

The API binds to 127.0.0.1 and rejects non-local `Host` headers (blocks DNS rebinding).
Mutating requests need an `X-PipeCrate-Client` header. Browsers cannot send that header
cross-origin without a CORS preflight, and none is allowed, so other websites cannot
drive the API. Users choose project folders, but every path is resolved (symlinks
followed) and must sit strictly inside an allowed root (default: home) with no hidden
components. After registration, projects are addressed by ID. Non-empty folders need
explicit confirmation, and existing files are never overwritten.
Deleting volumes requires `confirm` to equal the project ID.

## 4. Dependency model

Modules declare **capabilities** they `provide` and capabilities they depend on.
Dependencies can be conditional, using a constrained `when` clause:

```yaml
dependencies:
  - capability: iceberg.catalog
    when: {path: config.lakehouse.enabled, equals: true}   # or: {path: mode, in: [...]}
    reason: Query Iceberg tables through the lakehouse catalog
```

Resolution rules for each active dependency:

1. Exactly one enabled module provides the capability: it is used.
2. More than one enabled provider: error `ambiguous_provider`.
3. No enabled provider, but exactly one registered module provides it with
   `implicitProvider: true` (infrastructure such as a metadata database): it is added
   automatically, and the reason is recorded and shown.
4. Otherwise: `missing_dependency` (with the candidate modules listed) or `no_provider`.

The result is ordered topologically, providers first, with alphabetical tie-breaking so
output is deterministic. Cycles are reported as errors.

## 5. File ownership

| Ownership | Behaviour |
|---|---|
| `managed` | Regenerated. If the on-disk hash differs from the lock, the user edited it: `conflict`, not overwritten without `--force`. |
| `seed` | Written once if absent (README, .gitignore), then owned by the user. |
| *(not generated)* | Pipeline code and anything else the user writes are never touched. |

Files of a removed module are deleted only if unmodified. Edited ones are kept and
reported. Local Compose changes belong in `deploy/compose/compose.override.yaml`, which
both the scripts and the adapter load when present.

## 6. Module contract

A module is a directory `modules/<id>/`:

```text
module.yaml          # manifest (validated by ModuleManifest)
config.schema.json   # JSON Schema for the module's config (also future UI forms)
defaults.yaml        # defaults merged under the user's config
compose/compose.yaml.j2   # services/volumes fragment (service and job modules)
config/*.j2          # extra files, declared under spec.files with a dest path
docs/README.md       # copied into the generated project's docs/modules/<id>.md
<any folder>/        # copied verbatim when listed under spec.assets (e.g. app source)
```

Key manifest fields: `runtimeKind` (`service | job | logical | external`), `maturity`
(`stable` = runtime-verified, `experimental` = warns, `unsupported` = blocks), `targets`,
`modes`, `provides`, `dependencies`, `conflicts`, `implicitProvider`, `assets` (files or
folders copied verbatim, skipping build output and caches; managed like other files),
`compose.services`
(must equal what the template renders), `secrets` (become `.env.example` keys), `ports`
(paths into config, used for conflict checks and docs), and `resources.memoryMb`.

Template rules: Jinja2 sandbox with strict undefined variables. Comments use
`{## ##}` because `{#` appears in shell. Context: `project`, `module`, `modules`,
`edges`, `providers`, `data`, `features`, `secrets`, `services`.

**Definition of done for a module:** schema plus defaults, the docs page, resolver and
golden tests, and (for `stable`) a passing Docker integration test. Do not add a
module that cannot run; mark it `unsupported` with a note instead.

## 7. MVP plan and status

| Phase | Scope | Status |
|---|---|---|
| **0: contracts and core** | Spec/manifest models, registry, resolver, validator, planner, generator, lockfile, MinIO and Trino manifests, unit tests | **Done** |
| **1: factory UX** | CLI, Compose adapter, `setup.sh`, golden tests, Trino Docker test, FastAPI local API, React UI (6-step onboarding wizard: workspace, industry, warehouse, sources, configure, review; open folder, module picker with live resolution, schema-driven config, plan preview with file contents, generate, up/down/status/logs) | **Done** |
| **2: customer-data-platform slice** | Iceberg catalog module (Polaris, pending validation), implicit Postgres for catalog and Airflow metadata, Trino `iceberg` catalog, Spark job module, dbt job module (adapter TBD), Airflow, bucket provisioning, fixture dataset to a Gold mart to a verified Trino query, ingestion (dlt, BigQuery exports via Trino, Airbyte `external`) | Postgres and SeaweedFS (with buckets) done; rest deferred (D-015) |
| **3: change management** | Conditional `spec.files`, environment overlays, module add/remove UX, CI templates, upgrade warnings for stateful modules | Partly done (plan/diff/ownership already exist) |
| **4: beyond MVP** | Kafka, Flink, Debezium; Helm adapter; external modes; observability | Not started |

### Recommended next steps (in order)

Direction since D-015: a self-hosted, Elton-style ELT product. The PipeCrate App
(`pipecrate-runtime`) is where users manage pipelines. Milestones:

1. ~~**M1** App skeleton: module, API, metadata schema, admin sign-in, credential
   encryption~~ Done (D-016).
2. ~~**M2** Destinations: PostgreSQL (any server, or the platform's own database with no
   stored credentials), connection test on save~~ Done (D-017).
3. ~~**M3** Sources (PostgreSQL, MySQL) and connections via dlt: table discovery with suggested
   sync modes, Run now, run history and logs, incremental (append/upsert) and full reload~~
   Done (D-018).
4. ~~**M4** Schedules (interval/daily/cron), cancel a run, pause; failure notifications
   (email, Slack, Telegram)~~ Done (D-020).
5. **M5** More sources (only ones that need no provider approval, D-019): SQL Server,
   MongoDB, Google Sheets, GA4 (service account), Facebook Ads (own ad accounts),
   Haravan, KiotViet, Shopify, HubSpot, generic REST API. Partial reload by date range.
6. **M6** Transformations (SQL with merge/overwrite/append). **M7** Alerts.
   **M8** More destinations: BigQuery, ClickHouse, S3 (Parquet), SQL Server.

Deferred: Iceberg catalog (Polaris), Spark, Airflow, conditional `spec.files`.
