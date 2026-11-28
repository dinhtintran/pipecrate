# PipeCrate App (`pipecrate-runtime`)

The web app you use day to day once the platform is running. Version 0.1.0 provides:

- sign-in;
- **Sources**: PostgreSQL and MySQL/MariaDB;
- **Destinations**: PostgreSQL;
- **Connections**: pick tables, how each one syncs, and when it runs;
- **Runs**: Run now, full reload, cancel, run history with row counts and logs;
- **Notifications**: email, Slack or Telegram when a connection fails.

## Open it

Start the platform (`./scripts/up.sh`), then open `http://127.0.0.1:8070` (the port is
`config.ports.app`). Sign in as `admin` (`config.adminUser`). The password is
`PIPECRATE_ADMIN_PASSWORD` in this project's `.env`. Change it under **Account** after
the first sign-in.

## How it runs

- Compose builds the image from `deploy/runtime/`, which holds the app's source. The
  `pull_policy: build` setting rebuilds it on every `up`. Unchanged steps come from
  Docker's cache, so later starts are quick. The first build downloads Python and
  Node.js packages and takes a few minutes.
- It stores its data in the `pipecrate_runtime` database of the PostgreSQL module,
  which PipeCrate adds automatically. Migrations run on every start.
- The admin user is created on the **first** start only. Changing
  `PIPECRATE_ADMIN_PASSWORD` afterwards has no effect.

## Destinations

A destination is where connections load data. PostgreSQL is available now; BigQuery,
ClickHouse, SQL Server and S3 are listed as coming soon.

- **This platform's PostgreSQL**: one click, no password. It is offered when the
  PostgreSQL module has databases in `config.databases` (the wizard's PostgreSQL warehouse
  creates `analytics`). No credentials are stored: the app uses the platform's admin role
  each time, so rotating `POSTGRES_ADMIN_PASSWORD` keeps working.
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

A source is a database PipeCrate reads from. It never writes to it, so a read-only user is
enough.

- **Types:** PostgreSQL 12+ and MySQL 5.7+ / MariaDB 10.3+. Coming soon: SQL Server,
  MongoDB, Google Sheets, GA4, Facebook Ads, Haravan, KiotViet, Shopify, HubSpot and REST
  APIs. Only sources you can connect with your own account are planned. Sources that
  need the provider's approval, such as Google Ads, Shopee or TikTok Shop, are not.
- **Saving runs a test.** It checks that the app can connect, and counts the tables the user
  can see.
- **TLS:** MySQL's `require` uses TLS without verifying the certificate. Choose `disable`
  for servers without TLS, which includes MariaDB by default.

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

- **Timezone:** times use `config.timezone` (default `Asia/Ho_Chi_Minh`). The editor shows
  the next run times as you pick.
- **Minimum gap:** runs start at most every 5 minutes.
- **Pause** stops scheduled runs and keeps the schedule. **Resume** picks it up again.
  Run now works while paused.
- **Still running:** if a scheduled time comes while the previous run is still going, it
  is recorded as **Skipped**, once per run.
- **After downtime:** if the app was down at a scheduled time, that run happens once when
  it is back. It does not run once for every missed slot.

## Runs

- **Run now** queues a run. A connection runs once at a time.
- **Each run is a separate process**, so a large table cannot slow down or crash the web
  app. At most `config.maxParallelRuns` runs (default 2) execute together, and the rest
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

## Notifications

Under **Notifications**, add one or more channels. Every channel gets a message when a
connection **starts** failing, and one more when it **works again**. Repeated failures in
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
- **Links:** set `config.publicUrl` (for example `https://data.example.com`) and each
  message links to the run. Without it, messages have no link.

## Secrets

| Variable | Used for |
|---|---|
| `PIPECRATE_ADMIN_PASSWORD` | Password of the first admin, used on first start only |
| `PIPECRATE_SECRET_KEY` | Encrypts stored source, destination and channel credentials |

Back up `PIPECRATE_SECRET_KEY`. If it changes or is lost, stored credentials cannot be
decrypted and must be entered again.

## Forgot the password

```bash
docker compose --project-directory deploy/compose -f deploy/compose/compose.yaml \
  --env-file .env exec pipecrate-runtime pipecrate-runtime reset-password admin
```

This also signs the user out on every device.

## Security notes

- Sessions use an HttpOnly, SameSite=Strict cookie. Only a hash of the session token is
  stored.
- Five failed sign-ins for one user from one address block that user from that address
  for up to 15 minutes. Twenty failures block the address for every user.
- The port binds to `deployment.bindAddress` (default `127.0.0.1`). To reach the app from
  other machines, put it behind a reverse proxy with HTTPS and set
  `config.secureCookies: true`.
- Notifications need outbound internet access: Slack (`hooks.slack.com`), Telegram
  (`api.telegram.org`), or your mail server. Slack webhook URLs and bot tokens are stored
  encrypted like passwords, and are masked in error messages.

## Limitations

- The connection test and the email check reach whatever host and port you enter, from
  inside the platform. Only signed-in users can run them.
- Platform destinations use the PostgreSQL admin role. Least-privilege loader roles come
  later.
- One timezone for the whole app. Notifications go to every channel; you cannot route a
  connection to one channel yet.
- Removing a table from a connection, or changing its prefix, leaves the old destination
  table in place. Drop it yourself if you no longer need it.
- Rows deleted in the source are not deleted in the destination, except with Replace or a
  full reload.
- There is one admin account. Inviting users and assigning roles come later.
- It needs the PostgreSQL module (`metadata.db`); no other metadata database is
  supported.
- If you edit the copied source in `deploy/runtime/`, PipeCrate reports it as a conflict
  on the next `generate`.
