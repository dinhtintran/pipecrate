# PipeCrate architecture and roadmap

Audience: contributors and coding agents. Decisions and open risks are in
[decisions.md](decisions.md); how to use the app is in [guide/](guide/01-start.md).

## 1. What PipeCrate is

One self-hosted platform with one web UI, in the spirit of Microsoft Fabric: data comes in,
lands in shared storage, and is queried, transformed, shown and watched from the same
place. Rules:

- **Open source only.** Every component has an OSI-approved license. Source-available
  licenses (BSL, ELv2, SSPL) are not used. Check the license before adding a component.
- **Self-hosted, single tenant** (D-015). Each business runs its own install.
- **Two kinds of users, one app.** Forms and buttons for people who do not write code,
  in the style of Elton. A SQL editor and notebooks for people who do. Both work on the
  same data.
- **A fixed stack.** PipeCrate is installed as a whole by `deploy/install.sh`. It does not
  generate projects (D-021).

## 2. Components

| Fabric idea | PipeCrate | Status |
|---|---|---|
| Data Factory (ingest, schedules) | The app: sources, connections, runs, schedules (dlt in a worker process per run) | Done (M1–M4) |
| Failure alerts | Email, Slack and Telegram channels | Done (M4) |
| OneLake (one shared store) | SeaweedFS (S3) + Apache Iceberg tables + Lakekeeper (Iceberg REST catalog) | Done (F1) |
| SQL endpoint | Trino over the lakehouse | Done (F1); used by the app |
| SQL editor | Built into the app; read-only through Trino access control | Done (F2) |
| Notebooks | Built into the app: SQL cells, and Python cells in Jupyter kernels (Kernel Gateway) that read the lakehouse through the app | Done (F3) |
| Transformations | A saved SELECT written to a lakehouse table (replace, add, or update by key), run now, on a schedule, or after a connection; run by the same runner through Trino | Done (F4) |
| Dashboards | Built into the app: tiles (charts, numbers, tables, notes) over lakehouse tables, read-only, cached until new data arrives | Done (F5) |
| More sources | SQL Server, MongoDB, a generic REST API, CSV and Excel uploads, through the same connections and workers (D-028, D-029) | Done (F6); Google Sheets in opt-in preview |

## 3. Code map

| Path | Responsibility |
|---|---|
| `src/pipecrate/app.py` | FastAPI app: security middleware, auth routes, router wiring, SPA serving |
| `src/pipecrate/settings.py` | Settings from `RUNTIME_*` environment variables (set by `deploy/compose.yaml`) |
| `src/pipecrate/db.py`, `migrations/` | SQLAlchemy models; Alembic migrations run on every start |
| `src/pipecrate/auth.py`, `security.py` | Users, sessions, login throttle; scrypt hashes; Fernet vault for credentials |
| `src/pipecrate/connectors.py` | Form fields, test results and friendly errors shared by sources, destinations and channels |
| `src/pipecrate/sources/`, `destinations/`, `channels/` | Typed connector kinds |
| `src/pipecrate/routes/` | API routes: connectors (generic CRUD + test), connections, runs, channels |
| `src/pipecrate/runner.py`, `worker.py` | Runner thread (claims runs, starts one worker process per run, cancels); worker runs dlt |
| `src/pipecrate/schedule.py`, `scheduler.py` | Schedule rules and next times; queuing due runs, and transformations that follow a connection |
| `src/pipecrate/notifier.py` | Which run outcomes send messages, and delivery |
| `src/pipecrate/sql.py`, `routes/sql.py` | SQL editor: read-only queries, browsing, saved queries |
| `src/pipecrate/charts.py`, `routes/dashboards.py` | Dashboards: tile SQL from forms, read-only queries, the result cache |
| `src/pipecrate/transform.py`, `routes/transformations.py` | Transformations: the statements for each mode, saving, running; runs are in `runs` like connection runs |
| `src/pipecrate/kernels.py`, `routes/notebooks.py` | Notebooks: saving, running cells, Python sessions, `sql()` for kernels |
| `src/pipecrate/lakehouse.py` | Catalog setup, dlt's Iceberg destination, Trino client and the upsert MERGE |
| `web/` | React + Vite UI |
| `deploy/` | `compose.yaml` (the whole platform), `.env.example`, `install.sh` and `install.ps1` (Windows); `notebooks/` is the kernel image |
| `tests/app/`, `tests/integration/` | Unit tests; Docker tests that run `deploy/compose.yaml` |

## 4. Security model

- App APIs enforce Admin, Editor or Viewer access using a signed-in session (HttpOnly,
  SameSite=Strict cookie, with only a hash of the token stored). Health is public.
- Mutating requests need the `X-PipeCrate-Client` header, which browsers cannot send
  cross-site without a CORS preflight. None is allowed.
- Credentials are encrypted with a key derived from `PIPECRATE_SECRET_KEY` and are never
  sent back to the browser.
- Ports bind to `127.0.0.1` by default. Remote access goes through a reverse proxy with
  HTTPS.
- Notebook Python code runs in its own container on a network shared only with the app.
  Admins and Editors can run Python. Each kernel reads the lakehouse through the app
  with a per-kernel token tied to its user's current role (D-024).

## 5. Roadmap

Work one slice at a time; each ends with something a user can see working.

1. ~~**M1–M4** App, destinations, sources and connections (dlt), schedules, cancel, pause,
   notifications~~ Done (D-016 to D-020).
2. ~~**F1 Lakehouse.** SeaweedFS + Lakekeeper + Trino in `deploy/compose.yaml`; a default
   "Lakehouse" destination; upserts merged by Trino~~ Done (D-022).
3. ~~**F2 SQL editor.** Browse lakehouse tables, run queries through Trino, save queries~~
   Done (D-023).
4. ~~**F3 Notebooks.** SQL and Python cells, connected to the lakehouse with no setup~~
   Done (D-024).
5. ~~**F4 Transformations.** A SELECT written to a table (replace, add, update by key), run
   now, on a schedule, or after a connection~~ Done (D-025).
6. ~~**F5 Dashboards.** Built into the app (not Superset): charts, numbers, tables and notes
   over lakehouse tables~~ Done (D-026).
7. ~~**Users and roles.** Admin, Editor and Viewer permissions with a Users page~~ Done.
8. **F6 More sources.** ~~SQL Server, MongoDB, REST API, CSV and Excel uploads~~ Done
   (D-028, D-029). Verify Google Sheets with a shared spreadsheet and a customer-owned
   service account before enabling it by default; then GA4 and Drive (D-019).
9. **Later.** More sources (D-019 list), data alerts, real-time
   (Kafka, Flink).
