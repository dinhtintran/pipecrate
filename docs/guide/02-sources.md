## Sources {#sources}

A source is where a connection reads data. PipeCrate **only reads** from sources: it never
changes, adds or deletes anything there. Admins add sources; Editors use them in
connections.

**To add one:** open **Sources**, press **Add source**, choose the type, fill in the form and
press **Create source**. Saving runs **Test connection**. A failing test still saves, and the
list shows **Failing** until a test passes. Passwords and keys are encrypted when saved and
never shown again; when editing, leave a secret field blank to keep the saved value.

| Type | Read with | Sync modes |
|---|---|---|
| PostgreSQL, MySQL / MariaDB, SQL Server | A read-only database user | Replace, Append, Upsert |
| MongoDB | A connection string with the `read` role | Replace, Append, Upsert |
| REST API | A token, API key or user name and password | Replace, Append, Upsert |
| Google Sheets, Google Analytics 4 | A Google service account key | Replace, Update by key / by day |
| Amazon S3, Google Cloud Storage, Azure Data Lake Storage | Read access to the bucket or container | Replace, Append new or changed files |
| CSV Upload, Excel Upload | The uploaded file | Replace, Update by key |

**Coming soon:** Google Drive, Shopify, HubSpot, Facebook Ads, Haravan and KiotViet.

### PostgreSQL {#source-postgres}

Works with PostgreSQL 12 or newer, including Amazon RDS, Cloud SQL, Azure Database and
Supabase.

#### Create a read-only user

Run this as an administrator, replacing `shop` with the database and `public` with each
schema to read:

```sql
CREATE ROLE pipecrate_reader LOGIN PASSWORD 'choose-a-long-password';
GRANT CONNECT ON DATABASE shop TO pipecrate_reader;
GRANT USAGE ON SCHEMA public TO pipecrate_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO pipecrate_reader;
-- tables created later are readable too
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO pipecrate_reader;
```

On PostgreSQL 14 or newer, `GRANT pg_read_all_data TO pipecrate_reader;` gives read access
to every schema at once.

#### Fill in the form

| Field | What to enter |
|---|---|
| Host | The server name or IP, such as `db.example.com`. Not `localhost`: see [Reaching servers from PipeCrate](#reaching-servers-from-pipecrate) |
| Port | `5432` unless the server uses another |
| Database | The database name, such as `shop` |
| Username, Password | The read-only user |
| SSL mode | `require` or stricter for servers reached over the internet; `prefer` uses TLS when offered |

**Test connection** signs in and counts the tables the user can see in `public`. A count of
zero means the user lacks `USAGE` or `SELECT`, or the database name is wrong. Other schemas
are chosen when you create the connection.

### MySQL / MariaDB {#source-mysql}

Works with MySQL 5.7 or newer and MariaDB 10.3 or newer, including Amazon RDS and Cloud SQL.

#### Create a read-only user

```sql
CREATE USER 'pipecrate_reader'@'%' IDENTIFIED BY 'choose-a-long-password';
GRANT SELECT, SHOW VIEW ON shop.* TO 'pipecrate_reader'@'%';
```

#### Fill in the form

Enter the host, port (`3306`), database, user and password.

> [!NOTE]
> **SSL mode** `require` encrypts the connection but does not verify the server
> certificate. MariaDB servers have no TLS by default: choose `disable` for them on a
> private network.

**Test connection** signs in and counts the tables visible in the database.

### SQL Server {#source-sqlserver}

Works with SQL Server 2016 or newer and Azure SQL Database. No Microsoft driver is needed.

#### Create a read-only login

SQL Server authentication must be enabled (mixed mode). Windows (Active Directory) logins
are not supported.

```sql
CREATE LOGIN pipecrate_reader WITH PASSWORD = 'Choose-a-long-password-1';
USE shop;
CREATE USER pipecrate_reader FOR LOGIN pipecrate_reader;
ALTER ROLE db_datareader ADD MEMBER pipecrate_reader;
```

On **Azure SQL**, create a contained user in the database instead:
`CREATE USER pipecrate_reader WITH PASSWORD = '…'; ALTER ROLE db_datareader ADD MEMBER
pipecrate_reader;`

#### Fill in the form

| Field | What to enter |
|---|---|
| Host | Such as `myserver.database.windows.net` for Azure SQL |
| Port | `1433` |
| Database | The database to read |
| Username, Password | The login above |
| SSL mode | `require` for servers reached over the internet (Azure SQL needs it), `request` to encrypt when the server offers it, `disable` for none |

> [!IMPORTANT]
> Azure SQL refuses unknown addresses. In the Azure portal, open the SQL server,
> **Networking**, and add the public IP of the machine that runs PipeCrate.

Connections are opened read-only. **Test connection** counts the tables visible in `dbo`.

### MongoDB {#source-mongodb}

Works with MongoDB 4.4 or newer and MongoDB Atlas.

#### Get the connection string {#mongodb-uri}

- **Atlas:** open the cluster, press **Connect**, choose **Drivers**, and copy the
  `mongodb+srv://…` string. Replace `<password>` with the user's password.
- **Your own server:** `mongodb://user:password@host:27017/?authSource=admin`.
- Create a database user with the **read** role on the database (Atlas: **Database
  Access**, **Add new database user**, built-in role *Only read any database* or a custom
  `read` role).

> [!IMPORTANT]
> Atlas only accepts listed addresses: open **Network Access** and add the public IP of
> the machine that runs PipeCrate.

Then enter the database name. Each collection becomes a table:
- Columns come from a sample of documents; fields that appear later are added when they
  arrive. Objects and arrays are kept as JSON text in one column.
- `_id` is the key. Choose a time field such as `updated_at` as the cursor for Upsert or
  Append; each run then asks MongoDB only for documents changed since the last run.
- Decimal values keep their precision; ObjectIds become text.

### REST API {#source-rest-api}

For an HTTP API that returns JSON.

| Field | What to enter |
|---|---|
| Base URL | The start of every address, such as `https://api.example.com` |
| Authentication | **Bearer token**; **API key in a header** or **in the query** (then give the header or parameter name, such as `X-API-Key`); **Basic** (a user name and password); or **None** |
| Endpoints | One per line, see below |
| Records at | Optional: where the list of records is in each response, such as `data` or `results.items` |

#### Endpoints {#rest-endpoints}

One line per table: a table name, a colon and the path after the base URL.

```text
orders: /v1/orders
customers: /v1/customers
/v1/products
```

A line with only a path names the table after its last part (`products`). PipeCrate detects
where the records are and how the API pages (next links, cursors, offsets, page numbers)
when **Records at** is empty.

**Test connection** reads the first page of the first endpoint. Every run reads all pages.
Append and Upsert keep only records whose cursor is newer than the last run, and Upsert
needs an `id` field. Objects and arrays are kept as JSON text.
