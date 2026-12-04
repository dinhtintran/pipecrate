# PipeCrate

PipeCrate is a self-hosted data platform built only on open-source components. One
install gives a business one place to bring its data together, query it and act on it:

- **Sources and connections:** copy tables from databases (PostgreSQL, MySQL, SQL Server,
  MongoDB), JSON APIs and CSV or Excel files on a schedule,
  with no code.
- **Runs:** history, logs, cancelling, and failure messages by email, Slack or Telegram.
- **Lakehouse:** loaded tables land as Apache Iceberg tables in built-in storage
  (SeaweedFS, Lakekeeper catalog).
- **SQL:** an editor in the app to browse tables, run queries (Trino) and save them.
- **Notebooks:** SQL and Python cells (Jupyter kernels) on the lakehouse, with tables
  and charts kept next to the code.
- **Transformations:** a SQL query whose result is saved as a new table, run on demand, on a
  schedule, or after a connection loads.
- **Dashboards:** charts, numbers and tables from lakehouse tables on one page, updated when
  new data arrives.
- **Users:** grant Admin, Editor or Viewer access. Viewers can read dashboards.
- **Next:** more sources. See the roadmap in
  [docs/architecture.md](docs/architecture.md).

People who do not write code use forms. People who know SQL or Python use the SQL editor
and notebooks on the same data.

> **Status: early (v0.1).** Sources (PostgreSQL, MySQL, SQL Server, MongoDB, REST API,
> CSV, Excel), the lakehouse (and PostgreSQL)
> as destinations, connections, schedules, run history, notifications, the SQL editor,
> notebooks, transformations, dashboards and user roles work.

## Install

Needs Docker Engine with the Compose plugin (v2.20+), and about 6 GB of memory for
Docker: the SQL engine takes up to 2 GB (`TRINO_MEMORY`) and notebook Python up to 2 GB
(`NOTEBOOK_MEMORY`).

```bash
./deploy/install.sh
```

The script creates `deploy/.env` with generated passwords, builds the image and starts
everything. Open `http://127.0.0.1:8070` and sign in as `admin`. The password is
`PIPECRATE_ADMIN_PASSWORD` in `deploy/.env`.

Run the script again to upgrade. Settings and data are kept. Other operations use Docker
Compose directly:

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env ps      # status
docker compose -f deploy/compose.yaml --env-file deploy/.env logs -f pipecrate
docker compose -f deploy/compose.yaml --env-file deploy/.env down    # stop; data is kept
```

Settings (port, timezone, public address) are listed in
[deploy/.env.example](deploy/.env.example). Open **Docs** in the app or go to
[the local documentation](http://127.0.0.1:8070/docs). The Markdown source is
[docs/guide/](docs/guide/01-start.md).

## Development

Needs Python 3.11+ with [uv](https://docs.astral.sh/uv/), and Node.js 20+.

```bash
uv sync
uv run pytest                    # unit tests
uv run pytest -m integration     # needs Docker: builds the image and runs real syncs
uv run ruff check .
cd web && npm install && npm run dev   # UI with hot reload on :5175, proxies to :8070
```

| Path | What |
|---|---|
| `src/pipecrate/` | The app: FastAPI API, SQLAlchemy models and Alembic migrations, runner and worker (dlt), schedules, notifications |
| `web/` | React UI, served by the app |
| `deploy/` | The fixed Compose stack and the installer |
| `tests/app/`, `tests/integration/` | Unit tests; Docker tests against `deploy/compose.yaml` |
| `docs/` | Architecture and roadmap, decisions, user guide |

### Branches and pull requests

```
feature/…, fix/…  ──PR──▶  dev  ──PR (release)──▶  main
                             ▲                        │
                             └──── merge main back ◀──┘  (after a hotfix)
```

- **`main`** is what people install: always releasable. It changes only through a pull
  request from `dev` (a release) or from `hotfix/…`.
- **`dev`** is where finished work comes together. It is the default branch, so pull
  requests target it unless you choose otherwise.
- **Work** happens on short branches from `dev`: `feature/<what>`, `fix/<what>`,
  `docs/<what>`, `chore/<what>`. Open a pull request into `dev`; **squash** it when merging
  (one commit per change on `dev`). The branch is deleted after the merge.
- **Release:** open a pull request from `dev` into `main` and merge it with a **merge
  commit** (not squash), so `main` and `dev` keep the same commits. Run the integration
  tests first (Actions → *Integration tests* → Run workflow).
- **Hotfix:** branch `hotfix/<what>` from `main`, pull request into `main`, then merge `main`
  back into `dev`.

**Checks:** every pull request into `dev` or `main` runs CI (`.github/workflows/ci.yml`):
Ruff and the unit tests, the UI type check and build, both Docker images and the Compose
file. Both branches require the **CI ok** check, a pull request, and resolved review
comments; force pushes and deleting them are blocked. `main` also requires the branch to be
up to date with `main` before merging, and the rules apply to admins too. Dependabot opens
weekly, grouped update pull requests into `dev`.

The earlier project generator ("factory") and its wizard were removed (D-021). They are
kept in Git under the tag `factory-final-m4`.

License: [Apache-2.0](LICENSE).
