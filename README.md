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
[the local documentation](http://127.0.0.1:8070/#/docs). The Markdown source is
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

The earlier project generator ("factory") and its wizard were removed (D-021). They are
kept in Git under the tag `factory-final-m4`.

License: to be decided (see docs/decisions.md).
