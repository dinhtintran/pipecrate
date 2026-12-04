# PipeCrate

PipeCrate is a self-hosted data platform built only on open-source components. One
install gives a business one place to bring its data together, query it and act on it:

- **Sources and connections:** copy tables from databases (PostgreSQL, MySQL, SQL Server,
  MongoDB), JSON APIs, Google Sheets, Google Analytics 4, and CSV or Excel files, on a
  schedule, with no code.
- **Destinations:** the built-in lakehouse, PostgreSQL, MySQL/MariaDB, SQL Server,
  ClickHouse, BigQuery, Amazon S3, Google Cloud Storage, Azure Data Lake Storage and
  Microsoft Fabric.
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

> **Status: early (v0.1).** Everything listed above works. Destinations other than the
> lakehouse, PostgreSQL, MySQL and SQL Server have not yet been tried against real cloud
> accounts.

## Install

**You need:**
- **Docker** with Compose v2.20 or newer: Docker Desktop on Windows and macOS, or Docker
  Engine with the Compose plugin on Linux.
- **About 6 GB of memory for Docker.** The SQL engine takes up to 2 GB (`TRINO_MEMORY`) and
  notebook Python up to 2 GB (`NOTEBOOK_MEMORY`).
- **Git**, to get the code: `git clone https://github.com/dinhtintran/pipecrate.git`.

**macOS and Linux**, from the repository folder:

```bash
./deploy/install.sh
```

**Windows**, in PowerShell from the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\install.ps1
```

On Windows, Docker Desktop must use the **WSL 2** engine and **Linux containers** (its
default). WSL 2 gives Docker half of the computer's memory by default; with 8 GB of RAM
or less, raise it in `%UserProfile%\.wslconfig`:

```ini
[wsl2]
memory=6GB
```

Then run `wsl --shutdown` and start Docker Desktop again. `./deploy/install.sh` also works
in WSL or Git Bash.

The script creates `deploy/.env` with generated passwords, builds the images and starts
everything. The first run downloads and builds for several minutes. Open
`http://127.0.0.1:8070` and sign in as `admin`. The password is `PIPECRATE_ADMIN_PASSWORD`
in `deploy/.env`.

Run the script again to upgrade. Settings and data are kept. Other operations use Docker
Compose directly:

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env ps      # status
docker compose -f deploy/compose.yaml --env-file deploy/.env logs -f pipecrate
docker compose -f deploy/compose.yaml --env-file deploy/.env down    # stop; data is kept
```

Settings (port, timezone, public address) are listed in
[deploy/.env.example](deploy/.env.example). To change them before the first start, run the
script with `--no-start` (`-NoStart` on Windows), edit `deploy/.env`, then run it again.
Open **Docs** in the app or go to [the local documentation](http://127.0.0.1:8070/docs). The
Markdown source is [docs/guide/](docs/guide/01-start.md).

**If something goes wrong:**

| Message | What to do |
|---|---|
| `Bind for 127.0.0.1:5432 failed: port is already allocated` (or `:8070`) | Another program, often a local PostgreSQL, uses the port. Set `POSTGRES_PORT=5433` (or `PIPECRATE_PORT=8080`) in `deploy/.env` and run the script again. |
| `Docker is not running` | Start Docker Desktop and wait for "Engine running". |
| `$'\r': command not found`, or `sh: syntax error` in a container's log | The files were checked out with Windows line endings, before the repository fixed them. Get a fresh clone, or in the clone (this drops uncommitted changes): `git rm -r --cached . && git reset --hard`. |
| `running scripts is disabled on this system` | Run it as shown above, with `-ExecutionPolicy Bypass`. |
| `Docker Desktop is set to Windows containers` | Right-click the Docker icon, choose **Switch to Linux containers**. |
| A container restarts or the install stops at `trino` or `notebooks` | Docker has too little memory: give it at least 6 GB (see above). |


## Development

Needs Python 3.11+ (CI uses 3.13) with [uv](https://docs.astral.sh/uv/), and Node.js 22.
The same commands work in PowerShell on Windows.

```bash
uv sync
uv run pytest                    # unit tests
uv run pytest -m integration     # needs Docker: builds the image and runs real syncs
uv run ruff check src tests
cd web && npm ci && npm run dev  # UI with hot reload on :5175
```

The dev server sends `/api` calls to the app on `:8070`, so start the platform with the
install script first.

| Path | What |
|---|---|
| `src/pipecrate/` | The app: FastAPI API, SQLAlchemy models and Alembic migrations, runner and worker (dlt), schedules, notifications |
| `web/` | React UI, served by the app |
| `deploy/` | The fixed Compose stack and the installer |
| `tests/app/`, `tests/integration/` | Unit tests; Docker tests against `deploy/compose.yaml` |
| `docs/` | Architecture and roadmap, decisions, user guide |

### Planning work

Work is tracked as GitHub issues on the
[PipeCrate project board](https://github.com/users/dinhtintran/projects/1)
(Todo → In progress → In review → Done).

- **New work:** open an issue with the *Bug*, *Feature* or *Task* form; it lands on the
  board in Todo. Add an `area:…` label; set *Priority* (P0 urgent … P3 low) and *Size*
  (XS … XL) on the board.
- **Taking it:** assign yourself and move the card to *In progress*, then branch from
  `dev` as below.
- **Finishing it:** write `Closes #<issue>` in the pull request. Merging it closes the
  issue and moves the card to *Done*.
- `blocked` marks an issue waiting on something else; say what in a comment.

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
