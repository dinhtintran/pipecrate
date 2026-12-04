## Connections {#connections}

A connection copies selected tables of one source into one destination. Editors and Admins
create them.

1. Open **Connections** and press **Create connection**.
2. Choose the **Source** and the **Destination**, and give the connection a **Name**.
3. Set the **Table name prefix**. Each table lands as `<prefix><table>` in the destination's
   schema, dataset or folder. It defaults to the source's name.
4. In **Tables**, choose the schema (for a database), the spreadsheet link (Google Sheets)
   or the property (Google Analytics 4), then tick the tables to load and choose how each
   syncs.
5. Optionally set a **Schedule** on the right, then press **Create connection**.
6. Press **Run now** to load at once.

> [!IMPORTANT]
> Connections that load into the same schema need **different prefixes**. Two connections
> with the same prefix and table name write into the same destination table.

### Sync modes

When you pick tables, PipeCrate reads them from the source and suggests how each one should
sync:

| Mode | What a run does | Suggested when |
|---|---|---|
| Replace | Copies the whole table | No usable cursor column |
| Append new rows | Adds rows whose cursor value is newer than last time | Cursor, no primary key |
| Upsert changes | Reads new and changed rows by cursor, and replaces old versions by primary key | Cursor and primary key |

- **Cursor:** a column that grows when a row is added or changed, usually `updated_at`.
  PipeCrate looks for common names on date and time columns.
- **Primary key:** taken from the source table. Upsert is offered only when there is one.
- Columns added in the source later are added to the destination table on the next run.

> [!NOTE]
> Append and Upsert never see rows **deleted** in the source. Use Replace, or a **Full
> reload** now and then, when deletions matter.

Spreadsheets have **Update by key** instead of Upsert: see
[Spreadsheet options](#spreadsheet-options). Google Analytics 4 has **Upsert by day**: see
[Choose the property and reports](#ga4-property).

### Change a connection

**Edit** changes the tables and their modes. After changing how a table syncs, use **Full
reload** on the connection: it drops this connection's tables in the destination and loads
everything again.

## Schedules {#schedules}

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

## Runs {#runs}

- **Run now** queues a run. A connection or transformation runs once at a time.
- **Each run is a separate process**, so a large table cannot slow down or crash the web
  app. At most `PIPECRATE_MAX_PARALLEL_RUNS` runs (default 2) execute together, and the rest
  wait in the queue.
- **Run history** shows the status, duration, rows per table, and the error if any. The log
  is kept with the run. Times in the log are UTC. Passwords are masked, and the last 512 KB
  is stored.
- **Table upkeep:** after a run writes lakehouse tables, it also tidies them. It compacts
  many small files into larger ones, and removes table versions older than
  `PIPECRATE_LAKEHOUSE_RETENTION_DAYS` (default 7 days) together with their files. The log
  says when this happens (lines starting with "Upkeep"). If upkeep fails, the run still
  succeeds, since the data is loaded; the next run tries again.
- **The Runs page** lists every run, newest first, a page at a time. Search, the filters
  and the status chips apply to the whole history, not only the page shown. A connection
  or transformation page shows its own runs the same way.
- **Full reload** drops this connection's tables in the destination and copies everything
  again. Use it after changing how tables sync.
- **Each connection is its own pipeline**, with incremental positions stored in the
  destination. Use distinct table prefixes when connections share a schema or dataset.
- **A restart while a run is in progress** marks that run failed ("interrupted"). Queued
  runs start once the app is back.
- **Cancel run** stops a queued or running run.
  - Tables the run already finished keep their new rows, and the next run continues from
    there.
  - A run that does not stop within 15 seconds is killed.

> [!TIP]
> When a run fails, open it: the error names the problem in plain words, and the log below
> shows each step. See [Troubleshooting](#troubleshooting) for the common cases.
