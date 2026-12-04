# PipeCrate user guide

PipeCrate loads data from databases, apps and files into a destination, then lets you explore
and share it with SQL, notebooks and dashboards.

The guide is split into chapters, following the work: add a **source** (where data comes
from), add a **destination** (where it lands), create a **connection** between them, then
query the result. Source, destination, notification and connection forms have a **Setup
guide** button that opens the matching section next to the form, so you can read and fill
it in at the same time.

## Getting started {#getting-started}

### Open PipeCrate

From the repository root, install or start the platform with Docker Compose.

```bash
./deploy/install.sh
```

On Windows, run `powershell -ExecutionPolicy Bypass -File deploy\install.ps1` in PowerShell
instead (Docker Desktop with the WSL 2 engine and Linux containers). The repository's
README lists what each system needs and what to do when the install stops.

Open `http://127.0.0.1:8070`. This port serves the interface and the API. If you changed
`PIPECRATE_PORT`, use that port.

1. Sign in as `admin`. The first password is `PIPECRATE_ADMIN_PASSWORD` in `deploy/.env`.
2. Open **Account** and choose your own password.
3. For other people, open **Users** and add an account for each. See
   [Users and roles](#users-and-roles) for what each role can do.

> [!IMPORTANT]
> Back up `deploy/.env`. It holds `PIPECRATE_SECRET_KEY`, which encrypts every saved
> password and key. If it is lost, every source, destination and notification must be set
> up again.

### Run your first sync

1. Save this example as `orders.csv`.

   ```csv
   order_id,customer,total
   001,Ada,40.00
   002,Lin,24.50
   ```

2. Open **Sources**, press **Add source**, choose **CSV Upload**, choose the file and name
   the source **Orders**. Press **Create source**.
3. Open **Connections** and press **Create connection**. Choose **Orders** as the source and
   the built-in **Lakehouse** as the destination. Tick the `data` table, keep **Replace**,
   set the table name prefix to `orders_`, and press **Create connection**.
4. Press **Run now**. Open the run to see its status and row count. This example loads two
   rows.

### Query the results

Open **SQL** and run the query below. The default Lakehouse schema is `raw`.

```sql
SELECT order_id, customer, total
FROM raw.orders_data
LIMIT 10;
```

> [!TIP]
> Next: [Connections](#connections) explains the sync modes, [Runs](#runs) the logs, and
> [Dashboards](#dashboards) how to share the results.

### Reaching servers from PipeCrate

PipeCrate runs inside Docker. Host names in a form are looked up from inside the PipeCrate
container, not from your computer.

> [!WARNING]
> `localhost` and `127.0.0.1` mean the PipeCrate container itself. For a database on the
> same computer, use `host.docker.internal` (Docker Desktop on macOS and Windows) or the
> computer's network IP address (Linux). The database must accept connections from that
> address.

- **Firewalls and allow lists:** cloud databases (Azure SQL, Cloud SQL, RDS, ClickHouse
  Cloud, MongoDB Atlas) often accept only listed IP addresses. Add the public IP address of
  the machine that runs PipeCrate.
- **Test connection** on every source and destination form tells which step failed:
  reaching the host, signing in, or the permissions.

## How it runs {#how-it-runs}

- `deploy/compose.yaml` builds the image from this repository. Unchanged steps come from
  Docker's cache, so later starts are quick. The first build downloads Python and
  Node.js packages and takes a few minutes.
- The app keeps its own data in the `pipecrate` database of the bundled PostgreSQL.
  Migrations run on every start.
- The admin user is created on the **first** start only. Changing
  `PIPECRATE_ADMIN_PASSWORD` afterwards has no effect.
- Each run is a separate process, so a large table cannot slow down or crash the web app.
