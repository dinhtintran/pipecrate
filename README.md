# PipeCrate

**Pick your stack. Ship your data platform.**

PipeCrate is an open-source data engineering project factory. You declare the modules a
project needs in `pipecrate.yaml`. PipeCrate resolves their dependencies, validates the
configuration, and generates a standalone, Git-friendly project that runs with plain
Docker Compose. Only the modules you selected, plus their real dependencies, are
generated and started.

> **Status: early foundation (v0.1).** The core engine (spec, registry, resolver,
> validator, planner, generator), the Compose adapter, the CLI, and the local web UI/API
> work. The full `customer-data-platform` lakehouse stack is not built yet. See
> [docs/architecture.md](docs/architecture.md) for the plan and
> [docs/decisions.md](docs/decisions.md) for decisions and open risks.

## Requirements

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Docker Engine with the Compose plugin (v2.20+), only for running generated stacks
- Node.js 20+, only to build the web UI

## Quick start

### Web UI

```bash
./setup.sh            # check prerequisites, install the CLI, build the UI
uv run pipecrate ui   # open http://127.0.0.1:8090
```

Steps in the UI: create a project and **choose its working folder** (PipeCrate generates
the project into that folder), pick modules (dependencies resolve live), configure
(forms built from each module's schema), preview the generated files, generate, then
start, stop, inspect status and logs. **Open folder** adds an existing project. PipeCrate
remembers project folders in `~/.pipecrate/projects.yaml`; removing a project from the
list never deletes files. The server binds to 127.0.0.1 only. The API is documented at
`/api/docs`.

Project folders must be inside your home directory and not hidden. Change the allowed
locations with `PIPECRATE_ALLOWED_ROOTS` (separated by `:`) and the state directory with
`PIPECRATE_STATE_DIR`.

### CLI

```bash
uv run pipecrate modules list                 # what can I pick?
uv run pipecrate init my-platform -m trino --dir ~/projects/my-platform   # any folder
uv run pipecrate plan -p ~/projects/my-platform       # preview (writes nothing)
uv run pipecrate generate -p ~/projects/my-platform   # write project files
uv run pipecrate up -p ~/projects/my-platform         # start the selected services
uv run pipecrate status -p ~/projects/my-platform
uv run pipecrate down -p ~/projects/my-platform       # stop; data volumes are kept
```

The generated project does not need PipeCrate afterwards: `./scripts/up.sh`,
`./scripts/status.sh` and the others call Docker Compose directly.

## Commands

| Command | Effect |
|---|---|
| `modules list` | List the module catalog |
| `init NAME -m MODULE...` | Create a project directory with a `pipecrate.yaml` |
| `validate [--compose] [--json]` | Validate the spec and resolve dependencies (read-only) |
| `plan [--json]` | Preview module and file changes (read-only) |
| `generate [--force]` | Write files. Never touches running containers |
| `up [MODULE...]` / `deploy MODULE` / `deploy --all` | Start or update services |
| `status` / `logs MODULE` | Observed state and health / redacted logs |
| `down [--volumes]` | Stop. Deleting data needs `--volumes` and a confirmation |
| `ui [--port]` | Local web UI and API on 127.0.0.1 (default port 8090) |
| `open PATH` / `projects` / `forget ID` | Add, list, or remove managed project folders (files are never deleted) |

Exit codes: `2` validation failure, `3` unsupported module/target/mode, `4` missing
dependency, `5` runtime failure, `6` cancelled.

## Modules

| Module | Status |
|---|---|
| `trino` | Stable. Runtime-verified with `trinodb/trino:484` |
| `seaweedfs` | Stable. S3 object storage, runtime-verified with `chrislusf/seaweedfs:4.52`; creates `bronze`/`silver`/`gold` buckets |
| `postgres` | Stable. Metadata database, runtime-verified with `postgres:18.6-alpine`; added automatically when a module needs `metadata.db`, one database per consumer |
| `pipecrate-runtime` | Stable (0.1.0). The PipeCrate App: web app with sign-in to manage sources (PostgreSQL, MySQL), destinations (PostgreSQL) and connections, and run syncs with dlt on a schedule, with failure notifications (email, Slack, Telegram). Built by Compose from source copied into the project; added to every new project by the wizard |
| `minio` | Experimental. MinIO no longer publishes official images, so you must set `config.image` |

Other modules of the reference stack (Iceberg catalog, ingestion, dbt, Airflow, Spark) are
planned. They are deliberately not listed until they actually work; see the roadmap in
[docs/architecture.md](docs/architecture.md).

## Development

```bash
uv sync
uv run pytest                    # unit + golden-file tests
uv run pytest -m integration     # needs Docker; starts real Trino, SeaweedFS, Postgres and app containers
uv run ruff check .
cd apps/web && npm run dev       # UI with hot reload on :5173; run `pipecrate ui` too
```

The PipeCrate App (`modules/pipecrate-runtime/app/`) is a second Python package in the same
uv workspace, with its own React UI in `app/web` (`npm run dev` on :5174 proxies to a running
app on :8070).

Adding a module means adding `modules/<id>/` with a `module.yaml`, a config schema,
defaults, templates and docs. No core code changes are needed. See
[docs/architecture.md](docs/architecture.md#module-contract).

## Known limits

- Docker Compose is the only deployment target. Generated stacks are dev-grade, not
  production HA.
- The factory UI (`pipecrate ui`) is local and single-user by design: no login; it must never
  be exposed publicly. The PipeCrate App inside a generated project has sign-in.
- Saving from the UI rewrites `pipecrate.yaml`, so comments in that file are not kept.
- Cleanup: `pipecrate down -p <project> --volumes` deletes a project's containers and data.

License: to be decided (see docs/decisions.md).
