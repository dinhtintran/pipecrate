# PipeCrate user guide

How to use PipeCrate once it is installed (see the README). Version 0.1.0 provides:

- sign-in;
- **Sources**: PostgreSQL and MySQL/MariaDB;
- **Destinations**: the built-in Lakehouse (default), or PostgreSQL;
- **Connections**: pick tables, how each one syncs, and when it runs;
- **Runs**: Run now, full reload, cancel, run history with row counts and logs;
- **Notifications**: email, Slack or Telegram when a connection fails;
- **SQL**: query the lakehouse, save queries, download results as CSV.

## Open it

Install or start it with `./deploy/install.sh`, then open `http://127.0.0.1:8070` (the
port is `PIPECRATE_PORT`). Sign in as `admin` (`PIPECRATE_ADMIN_USER`). The password is
`PIPECRATE_ADMIN_PASSWORD` in `deploy/.env`. Change it under **Account** after the first
sign-in.

## How it runs

- `deploy/compose.yaml` builds the image from this repository. Unchanged steps come from
  Docker's cache, so later starts are quick. The first build downloads Python and
  Node.js packages and takes a few minutes.
- The app keeps its own data in the `pipecrate` database of the bundled PostgreSQL.
  Migrations run on every start.
- The admin user is created on the **first** start only. Changing
  `PIPECRATE_ADMIN_PASSWORD` afterwards has no effect.

## Destinations

A destination is where connections load data.

### Lakehouse (default)

PipeCrate creates a destination named **Lakehouse** on first start. Pick it for new
connections.

- Tables are stored as Apache Iceberg tables in the platform's own storage. Query them
  on the **SQL** page.
- The only setting is the **schema** (default `raw`).
- Upsert tables are first written to a hidden staging table (`_pc_stage_<table>`), then
  merged by primary key. A column added in the source appears in the lakehouse table on
  the next run.
- The connection test checks that the lakehouse catalog and the SQL engine answer.

### PostgreSQL

BigQuery, ClickHouse, SQL Server and S3 are listed as coming soon.

- **This platform's PostgreSQL**: one click, no password. It loads into the bundled
  `analytics` database. No credentials are stored: the app uses the platform's admin role
  each time, so rotating `POSTGRES_PASSWORD` keeps working.
- **Another server**: host, port, database, user, password, schema (default `raw`) and SSL
  mode. Use `require` or stricter for servers reached over the internet.
- **Saving runs the test.** It checks two things:
  - that the app can connect and sign in;
  - that the user may create tables in the schema, or create the schema if it does not
    exist.

  A failing test still saves, and the list shows **Failing** until a later test passes.
  The test never writes anything.
- **Passwords** are encrypted with `PIPECRATE_SECRET_KEY` and are never sent back to the
  browser. When editing, leave the password blank to keep the stored one.
- **Deleting** a destination does not touch data already loaded into it.

## Sources

A source supplies data for a connection. Read access is enough for a database or
spreadsheet. Admins manage sources and Editors can use them in connections.

- **Available** sources include PostgreSQL 12+, MySQL 5.7+ / MariaDB 10.3+, SQL Server
  2016+ / Azure SQL, MongoDB 4.4+ / Atlas, REST API, CSV Upload and Excel Upload.
- **Preview:** Google Sheets and Google Analytics 4 (off unless enabled).
- **Coming soon** includes Google Drive, Shopify, HubSpot, Facebook Ads, Haravan and
  KiotViet. To become available, a source
  must pass a real sync using customer-owned credentials and require no provider approval
  for production API access. See [the source roadmap](decisions.md#d-019-only-sources-that-need-no-provider-approval-accepted-2026-11-25).
- **Saving runs a test.** For a database it counts visible tables or collections. For a
  REST API it reads the first page of the first endpoint. For files and Sheets it checks
  the header and rows.
- **TLS:** MySQL's `require` uses TLS without verifying the certificate. Choose `disable`
  for servers without TLS, which includes MariaDB by default.

### SQL Server

Enter the host, port (1433), database, a SQL login with read access, and the encryption:
`require` for servers reached over the internet (Azure SQL needs it), `request` to encrypt
when the server offers it, `disable` for none. Windows (Active Directory) logins are not
supported. Connections are opened read-only. Tables work like PostgreSQL: Replace,
Append or Upsert with a cursor column.

### MongoDB

Paste a connection string (`mongodb://...` or `mongodb+srv://...` from MongoDB Atlas)
for a user with the `read` role, and the database name. Each collection is a table:
- Columns come from a sample of documents; fields that appear later are added when they
  arrive. Objects and arrays are kept as JSON text in one column.
- `_id` is the key. Choose a time field such as `updated_at` as the cursor for Upsert or
  Append; each run then asks MongoDB only for documents changed since the last run.
- Decimal values keep their precision; ObjectIds become text.

### REST API

For an HTTP API that returns JSON:
1. **Base URL**, such as `https://api.example.com`.
2. **Authentication:** a bearer token, an API key in a header or the query (give its name,
   such as `X-API-Key`), or Basic (a user name and password).
3. **Endpoints**, one per line: a table name, a colon and the path, such as
   `orders: /v1/orders`. A line with only a path names the table after its last part.
4. **Records at** (optional): where the list is in each response, such as `data`.
   PipeCrate detects it, and the paging style (next links, cursors, offsets, pages), when
   left empty.

Every run reads all pages. Append and Upsert keep only records whose cursor is newer than
the last run, and Upsert needs an `id` field. Objects and arrays are kept as JSON text.

### Google Analytics 4 (preview)

Turned on with Google Sheets (`PIPECRATE_GOOGLE_SHEETS_ENABLED=true`).
1. In Google Cloud, enable the **Google Analytics Data API** and create a service account
   with a JSON key (it can be the one used for Sheets).
2. In GA4, open **Admin, Property access management** and add the service account's email
   as a **Viewer**.
3. In **Sources**, add **Google Analytics 4**: choose or paste the key, and optionally the
   first day to load (the last 365 days when empty).
4. In **Connections**, enter the **property ID** (GA4: Admin, Property details), press
   **Load reports**, and pick reports: daily overview, traffic sources, pages, events,
   devices and locations. Keep **Upsert** with the `date` cursor.

Each run reads new days and also the last two days again, because GA4 keeps updating them;
Upsert replaces those rows, so numbers end up the same as in GA4.

### Spreadsheets: Google Sheets, Excel and CSV

These sources are read whole on each run. Each tab (or Excel sheet; a CSV file has one
table, `data`) becomes a table. When you create the connection, each tab has:
- **How to sync:** **Replace** rebuilds the table on each run. **Update by key** adds new
  rows and replaces rows whose key already exists; choose the **key column** (such as an
  order number). Each key must appear once in the tab.
- **Start cell:** where the column names are. PipeCrate suggests the first row with text;
  use, for example, `A3` when two title rows come first, or `B2` to skip a column.
- **Values:** **Text as is** keeps every value as text. **Detect** turns columns whose
  values are all numbers into numbers and all dates into dates, reading dates such as
  `02/11/2026` day first (31/12) or month first (12/31); ISO dates such as `2026-11-02`
  are always understood. Codes such as `001` stay text so their zeros are kept.

Column names come from the header row, made SQL-safe (`Mã đơn` becomes `ma_don`); they
must be unique. Limits: 256 columns, 100,000 data rows.

#### Google Sheets (preview)

The preview is off by default: set `PIPECRATE_GOOGLE_SHEETS_ENABLED=true` in `deploy/.env`
and run `./deploy/install.sh` again.
1. In Google Cloud, enable the **Google Sheets API** and create a service account with a
   JSON key (IAM, Service accounts, Keys, Add key, JSON).
2. In **Sources**, add **Google Sheets** and choose the key file or paste its JSON. Saving
   signs in and shows the service account's email. One source serves every spreadsheet
   shared with that email.
3. Share each spreadsheet with that email as **Viewer**.
4. In **Connections**, choose the source, paste the spreadsheet's link and press **Load
   tabs**, then pick tabs and their options as above.

Numbers are read as numbers (not as displayed, so `1.234.567 ₫` is `1234567`), and dates
as they are displayed. Each API response may be up to 5 MiB. See
[Google's service account setup](https://developers.google.com/workspace/guides/create-credentials).

#### Excel Upload

An `.xlsx` workbook up to 5 MiB; every sheet is a table. Whole numbers lose their `.0`,
dates are written as `2026-11-30` (with the time when there is one), and empty trailing
columns are ignored. Save older `.xls` files as `.xlsx` first.

#### CSV Upload

A UTF-8 file up to 5 MiB with a comma, semicolon or tab delimiter. Every row must have as
many cells as the header (a different count usually means broken quoting).

To refresh an uploaded file, edit the source, choose the new file, and run the same
connection. PipeCrate keeps the saved file encrypted and uses it on scheduled runs too.

## Connections

A connection copies selected tables of one source schema into a destination. Each table
lands as `<prefix><table>` in the destination's schema. The prefix defaults to the
source's name.

When you pick tables, PipeCrate reads them from the source and suggests how each one should
sync:

| Mode | What a run does | Suggested when |
|---|---|---|
| Replace | Copies the whole table | No usable cursor column |
| Append new rows | Adds rows whose cursor value is newer than last time | Cursor, no primary key |
| Upsert changes | Reads new and changed rows by cursor, and replaces old versions by primary key | Cursor and primary key |

The cursor is usually `updated_at`. PipeCrate looks for common names on date and time
columns. Columns added in the source later are added to the destination table on the next
run.

## Schedules

Each connection runs on one of these:

| Option | Example |
|---|---|
| Only when you press Run now | The default |
| Repeatedly | Every 15 minutes, or every 6 hours (counted from midnight: 00:00, 06:00, …) |
| At set times | 06:00 and 18:00, Monday to Friday |
| Cron expression | `30 7 * * 1-5` is 07:30 Monday to Friday |

- **Timezone:** times use `PIPECRATE_TIMEZONE` (default `Asia/Ho_Chi_Minh`). The editor shows
  the next run times as you pick.
- **Minimum gap:** runs start at most every 5 minutes.
- **Pause** stops scheduled runs and keeps the schedule. **Resume** picks it up again.
  Run now works while paused.
- **Still running:** if a scheduled time comes while the previous run is still going, it
  is recorded as **Skipped**, once per run.
- **After downtime:** if the app was down at a scheduled time, that run happens once when
  it is back. It does not run once for every missed slot.

## Runs

- **Run now** queues a run. A connection or transformation runs once at a time.
- **Each run is a separate process**, so a large table cannot slow down or crash the web
  app. At most `PIPECRATE_MAX_PARALLEL_RUNS` runs (default 2) execute together, and the rest
  wait in the queue.
- **Run history** shows the status, duration, rows per table, and the error if any. The log
  is kept with the run. Times in the log are UTC. Passwords are masked, and the last 512 KB
  is stored.
- **Full reload** drops this connection's tables in the destination and copies everything
  again. Use it after changing how tables sync.
- **Each connection is its own pipeline** with its own bookkeeping tables (`_dlt_*`) in the
  destination schema. Two connections into the same schema never touch each other's
  tables, and incremental positions live in the destination, so nothing is lost when the
  app container is recreated.
- **A restart while a run is in progress** marks that run failed ("interrupted"). Queued
  runs start once the app is back.
- **Cancel run** stops a queued or running run.
  - Tables the run already finished keep their new rows, and the next run continues from
    there.
  - A run that does not stop within 15 seconds is killed.

## SQL

The **SQL** page queries the lakehouse with Trino's SQL dialect.

- **Tables:** the left side lists schemas, tables and columns.
  - **Preview** shows a table's first 100 rows.
  - Clicking a column inserts its name into the query.
  - Staging and bookkeeping tables are hidden.
- **Run:** press **Run**, or Ctrl+Enter (⌘+Enter on a Mac).
  - When text is selected, only the selection runs.
  - **Default schema** lets you write `shop_orders` instead of `raw.shop_orders`.
- **Results:**
  - At most 1,000 rows are shown. Add a `LIMIT` or a filter to see other rows.
  - A query stops after 5 minutes.
  - **Download CSV** saves the rows shown.
- **Errors** show the line and column, and the cursor jumps there.
- **Saved queries:**
  - **Save…** names the query.
  - Open saved queries from the list at the top. Each has its own address
    (`#/sql/<id>`), so it can be bookmarked.
  - The unsaved query you are typing is kept in this browser.
- **Read-only:** the editor can read tables but not change them. Trino rejects
  `INSERT`, `DROP` and similar statements from the editor. To create a table from a
  query, use a [transformation](#transformations).

## Notebooks

A notebook is a page of **cells**. Each cell is SQL or Python, and keeps its last result
under it.

- **New notebook** on the **Notebooks** page creates one and opens it. Click the name to
  rename it. Changes are saved automatically ("All changes saved" at the top).
- **Cells:**
  - **+ SQL** and **+ Python** under a cell add a new one there. The arrows move a cell;
    ✕ deletes it (**Undo** brings it back).
  - **Run**, or Ctrl+Enter (⌘+Enter), runs a cell. Shift+Enter runs it and moves to the
    next one. **Run all** runs every cell from the top and stops at the first error.
  - The tables list works as on the SQL page: **Preview** adds a cell that shows the
    table, and clicking a column inserts its name into the cell you were editing.
- **SQL cells** work like the SQL editor: read-only, at most 1,000 rows, and an optional
  default schema per cell.
- **Python cells:**
  - `sql("SELECT ...")` returns a pandas DataFrame of the lakehouse, up to 100,000 rows.
    Add `schema="raw"` to name tables without their schema.
  - Variables stay from one cell to the next. `pd` (pandas) is already imported;
    NumPy, pyarrow and matplotlib are installed.
  - A DataFrame on the last line of a cell shows as a table (first 1,000 rows).
    matplotlib charts show as images.
  - **Stop** interrupts a running cell. **Restart Python** clears all variables.
  - Python stops after an hour without use. The next cell starts it again and says that
    earlier variables are gone; run the cells above again.
  - Each person has their own Python session per notebook, even in a shared notebook.
  - Python can read the lakehouse but not change it, and it cannot reach the platform's
    databases or storage directly. Files it writes stay in the notebook working folder
    (the `notebook-files` volume).
- **Clear outputs** removes every result, for instance before sharing or when the
  notebook gets too large to save.

## Transformations

A transformation turns loaded data into a new table: a SQL query, and where to save its
result. Use it to clean, join or summarise tables so that people (and notebooks) can work
from one tidy table.

- **New transformation** on the **Transformations** page opens the editor:
  - **Query:** a `SELECT`. Name tables with their schema, for example `raw.shop_orders`.
    **Preview** (or Ctrl+Enter, ⌘+Enter) shows the first 100 rows and changes nothing.
  - **Result table:** a schema and a table name. The schema is created if missing. It
    cannot be the schema that connections load into (`raw` by default); `mart` is a good
    choice.
  - **How each run writes it:**

    | Choice | What a run does |
    |---|---|
    | Replace the table | Rebuilds it from the query. Readers keep seeing the old table until the new one is ready |
    | Add to the table | Adds the rows the query returns. The first run creates the table |
    | Update by key | Adds new rows and replaces rows whose key already exists. Pick the key column(s); the query must return one row per key |

  - **When to run:** only when you press **Run now**, repeatedly, at set times (the same
    choices as connections), and optionally **after a connection**: it then runs every
    time that connection finishes loading successfully, so the result follows fresh data.
    When several loads finish before it starts, it runs once.
- **Runs** appear in **Runs** and on the transformation's page, with the log and the
  number of rows written. **Cancel run** stops the query. A table being replaced keeps
  its previous content.
- **Errors** name the problem and the line and column of your query. Failure messages
  (email, Slack, Telegram) work as for connections: one when it starts failing, one when
  it works again.
- **Pause** stops scheduled runs and runs after a connection. Run now still works.
- **Delete** removes the transformation and its history. The table it wrote stays in the
  lakehouse.
- Each run executes the whole query, and a run stops after an hour.
- Query the result like any table, in the **SQL** page or with `sql()` in a notebook.

## Dashboards

A dashboard puts charts, numbers and tables from your lakehouse tables on one page, for
people who do not write SQL.

- **Create dashboard** on the **Dashboards** page makes one and opens it. **Rename** gives it
  a name and a short description.
- **Add tile** opens the tile editor, with a live preview on the right:
  - **Type:** bar, line, area, pie, number, table or text (a note for readers).
  - **Data from a table:** pick the table, the column for the horizontal axis (or the pie's
    slices), how to group dates (day, week, month, quarter, year), an optional **Split by**
    column, and the values to show, such as *Sum of revenue* or *Count rows*.
  - **Data from SQL:** write a query. Charts use the first column as the axis and the
    number columns as values.
  - **Largest first** sorts bars and pie slices by value; **Stacked** stacks split bars or
    areas; **Numbers as** shows values as numbers or percents.
  - **Width** places the tile on a 12-column grid: a quarter, a third, half, two thirds or
    the full width.
- **On the dashboard**, hover a tile for its tools: show a chart as a table, edit, move it
  earlier or later, or delete it.
- **Fresh numbers:** a tile keeps its last result for 15 minutes, and every successful
  connection or transformation run clears it, so a dashboard follows new data. **Refresh**
  reads everything again now. Each tile shows when it was updated.
- Tiles are read-only, like the SQL page, and read at most 5,000 rows. More than eight
  groups are folded into "Other" (five slices plus "Other" in a pie).

## Notifications

Under **Notifications**, add one or more channels. Every channel gets a message when a
connection or transformation **starts** failing, and one more when it **works
again**. Repeated failures in
between send nothing, so a schedule of every 15 minutes cannot flood the chat.

| Channel | What you need |
|---|---|
| Email | An SMTP server: host, port, STARTTLS or SSL, a username and password (for Gmail or Microsoft 365, an app password), and the addresses to send to |
| Slack | An incoming webhook URL: create a Slack app in your workspace, turn on Incoming Webhooks, and add one for the channel |
| Telegram | A bot token from @BotFather, and the chat. Send the bot a message (or add it to a group), then press **Find chats** |

- **Saving checks the settings without posting anything.** Use **Send test message** to
  see a real message.
- **Delivery status:** the list shows when the last message was delivered, or why it was
  not.
- **Links:** set `PIPECRATE_PUBLIC_URL` (for example `https://data.example.com`) and each
  message links to the run. Without it, messages have no link.

## Secrets

| Variable | Used for |
|---|---|
| `PIPECRATE_ADMIN_PASSWORD` | Password of the first admin, used on first start only |
| `PIPECRATE_SECRET_KEY` | Encrypts stored source, destination and channel credentials |

Back up `PIPECRATE_SECRET_KEY`. If it changes or is lost, stored credentials cannot be
decrypted and must be entered again.

## Users and roles

An Admin opens **Users** and selects **Add user** to create an account. Copy the temporary
password shown after creation and share it securely. The user chooses a new password
at first sign-in.

| Access | Admin | Editor | Viewer |
| --- | --- | --- | --- |
| Manage users, notifications, sources and destinations | Yes | | |
| Create, edit and run connections and transformations | Yes | Yes | |
| Use SQL and notebooks | Yes | Yes | |
| Create and edit dashboards | Yes | Yes | |
| View dashboards | Yes | Yes | Yes |
| View run history | Yes | Yes | |

Editors can select existing sources and destinations and discover source tables in the
Connection editor. Users change their own password under **Account**. Changing a role or
resetting a password in **Users** signs the affected user out. Reset issues a new temporary
password. To step down as the last Admin, first promote another user.

## Forgot the password

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env \
  exec pipecrate pipecrate reset-password admin
```

This also signs the user out on every device.

## Security notes

- Sessions use an HttpOnly, SameSite=Strict cookie. Only a hash of the session token is
  stored.
- Five failed sign-ins for one user from one address block that user from that address
  for up to 15 minutes. Twenty failures block the address for every user.
- Ports bind to `PIPECRATE_BIND` (default `127.0.0.1`). To reach the app from other
  machines, put it behind a reverse proxy with HTTPS and set
  `PIPECRATE_SECURE_COOKIES=true`.
- Notifications need outbound internet access: Slack (`hooks.slack.com`), Telegram
  (`api.telegram.org`), or your mail server. Slack webhook URLs and bot tokens are stored
  encrypted like passwords, and are masked in error messages.

## Limitations

- Admins can run connection tests and email checks. The platform reaches the host and
  port entered in the form.
- Platform destinations use the PostgreSQL admin role. Least-privilege loader roles come
  later.
- One timezone for the whole app. Notifications go to every channel; you cannot route a
  connection to one channel yet.
- Removing a table from a connection, or changing its prefix, leaves the old destination
  table in place. Drop it yourself if you no longer need it.
- Rows deleted in the source are not deleted in the destination, except with Replace or a
  full reload.
- Dashboards have no shared filters yet, and tiles move with arrows rather than by
  dragging.
- Transformations cannot depend on each other yet, and an "Update by key" transformation
  does not delete rows that left the query; use Replace for that.
- Notebook Python sessions share one container. Grant the Admin and Editor roles to people
  trusted with all notebooks. Results appear when a cell finishes.
- The app's own data needs the bundled PostgreSQL; no other metadata database is
  supported.
