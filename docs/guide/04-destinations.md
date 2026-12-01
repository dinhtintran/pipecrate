## Destinations {#destinations}

A destination is where connections load data. Admins add destinations; Editors choose them
in connections.

**To add one:** open **Destinations**, press **Add destination**, choose the type, fill in
the form and press **Create destination**. Saving runs **Test connection**, which checks
sign-in and permissions without loading data; a run proves the rest by loading. A failing
test still saves, and the list shows **Failing** until a test passes. **Deleting** a
destination never touches data already loaded.

| Destination | Replace | Append new rows | Upsert changes |
|---|---|---|---|
| Lakehouse (built in), PostgreSQL, MySQL / MariaDB, SQL Server, ClickHouse, BigQuery, Microsoft Fabric Lakehouse | Yes | Yes | Yes |
| Amazon S3, Google Cloud Storage, Azure Data Lake Storage | Yes | Yes | No |

> [!TIP]
> Give every connection that loads into the same schema or dataset its own **table name
> prefix**, so tables of different sources cannot overwrite each other.

### Lakehouse (default) {#destination-lakehouse}

PipeCrate creates a destination named **Lakehouse** on first start. It needs no setup and is
the only destination the **SQL**, **Notebooks**, **Transformations** and **Dashboards** pages
read.

- Tables are Apache Iceberg tables in the platform's own storage.
- The only setting is the **schema** (default `raw`).
- Upsert first writes to a hidden staging table, then merges by primary key, keeping the
  newest row per key. A column added in the source appears on the next run.
- **Test connection** checks that the lakehouse catalog and the SQL engine answer.

### PostgreSQL {#destination-postgres}

Two choices at the top of the form:

- **This platform's PostgreSQL:** one click, no password. Loads into the bundled
  `analytics` database. The app signs in with the platform's admin role each time, so
  rotating `POSTGRES_PASSWORD` keeps working.
- **Another server:** any PostgreSQL 12 or newer that PipeCrate can reach.

#### Create a loading user

```sql
CREATE ROLE pipecrate_loader LOGIN PASSWORD 'choose-a-long-password';
GRANT CONNECT, CREATE ON DATABASE analytics TO pipecrate_loader;
```

`CREATE` on the database lets it create the `raw` schema and the `raw_staging` schema that
Upsert uses. To use schemas you created yourself, grant `USAGE, CREATE` on both instead.

#### Fill in the form

Enter the host, port (`5432`), database, user, password and **schema** (default `raw`).

> [!IMPORTANT]
> Choose **SSL mode** `require` or stricter for servers reached over the internet. `prefer`
> falls back to an unencrypted connection when the server offers no TLS.

**Test connection** signs in and checks that the user may create tables in the schema, or
create the schema when it does not exist yet. It never writes anything.

### MySQL / MariaDB {#destination-mysql}

Works with MySQL 8 and MariaDB 10.6 or newer.

#### Create the databases and user

Upsert stages rows in a second database, so create two:

```sql
CREATE DATABASE analytics;
CREATE DATABASE analytics_staging;
CREATE USER 'pipecrate_loader'@'%' IDENTIFIED BY 'choose-a-long-password';
GRANT ALL ON analytics.* TO 'pipecrate_loader'@'%';
GRANT ALL ON analytics_staging.* TO 'pipecrate_loader'@'%';
```

#### Fill in the form

| Field | What to enter |
|---|---|
| Host, Port | The server and `3306` |
| Database | `analytics` |
| Staging database | Leave empty to use `analytics_staging`; it must differ from the database |
| Username, Password | The user above |
| SSL mode | `require` for servers reached over the internet; `disable` only on a private network |

> [!WARNING]
> Without the staging database, Replace and Append work but **Upsert fails** with
> *Access denied to database analytics_staging*.

**Test connection** creates and drops a small check table in both databases. Tables appear
as `analytics.<prefix><table>`.

### SQL Server {#destination-sqlserver}

Works with SQL Server 2016 or newer and Azure SQL Database, without any Microsoft driver.

#### Create the database and login

```sql
CREATE DATABASE wh;
CREATE LOGIN pipecrate_loader WITH PASSWORD = 'Choose-a-long-password-1';
USE wh;
CREATE USER pipecrate_loader FOR LOGIN pipecrate_loader;
GRANT CREATE TABLE, CREATE SCHEMA TO pipecrate_loader;
```

To use schemas you created yourself, grant `ALTER, INSERT, UPDATE, DELETE, SELECT` on both
`raw` and `raw_staging` instead of `CREATE SCHEMA`.

> [!NOTE]
> SQL Server refuses a password that contains the login name.

#### Fill in the form

Enter the host, port (`1433`), database, **schema** (default `raw`), user and password.
Keep **Encryption** on `require` for Azure SQL and servers reached over the internet. On
Azure SQL, also allow the PipeCrate machine's IP under the server's **Networking**.

**Test connection** signs in and checks the permissions on both schemas without changing
anything. Tables appear as `wh.raw.<prefix><table>`; Upsert stages rows in `raw_staging`.
Text is stored as `nvarchar`, so Vietnamese text keeps its accents.

### ClickHouse {#destination-clickhouse}

Works with ClickHouse Cloud and your own ClickHouse server.

#### Create the database and user

```sql
CREATE DATABASE analytics;
CREATE USER pipecrate_loader IDENTIFIED BY 'choose-a-long-password';
GRANT CREATE TABLE, ALTER, DROP TABLE, INSERT, SELECT, TRUNCATE ON analytics.* TO pipecrate_loader;
```

#### Host and ports {#clickhouse-host}

PipeCrate reads over the **native** port and inserts over **HTTP**, so both must be
reachable.

| Server | TLS | Native port | HTTP port |
|---|---|---|---|
| ClickHouse Cloud | `require` | 9440 | 8443 |
| Own server, private network | `disable` | 9000 | 8123 |

For **ClickHouse Cloud**: open the service, press **Connect**, and copy the host, such as
`abc123.europe-west4.gcp.clickhouse.cloud`. The default user is `default` with the
password shown when the service was created.

> [!IMPORTANT]
> ClickHouse Cloud accepts only listed addresses. Open the service's **Settings**, **IP
> access list**, and add the public IP of the machine that runs PipeCrate.

**Test connection** signs in over HTTP, creates and drops a small check table, and checks
the native port. Tables appear as `analytics.<prefix><table>` (MergeTree, ordered by the
key). Upsert stages rows in `_staging__<table>`, then replaces the changed rows.

### Google BigQuery {#destination-bigquery}

1. **Create a key** with the BigQuery API enabled: see
   [Google service account key](#google-key). Link a **billing account** to the project:
   Replace and Upsert run BigQuery SQL statements.
2. **Create two datasets** (see below).
3. **Grant roles** to the service account's address:
   - **BigQuery Job User** on the project (**IAM & Admin**, **IAM**, **Grant access**);
   - **BigQuery Data Editor** on both datasets (open each dataset, **Sharing**,
     **Permissions**, **Add principal**).
4. **Add the destination:** enter the project ID, the dataset ID and its location, and
   choose or paste the key.

#### Datasets and location {#bigquery-datasets}

In BigQuery Studio, press the **⋮** next to the project and **Create dataset** twice: one
for the tables (such as `raw`) and one for staging (such as `raw_staging`).

> [!IMPORTANT]
> Both datasets must be in the **same location**, and the form's **Dataset location** must
> match it exactly: a multi-region such as `US` or `EU`, or a region such as
> `asia-southeast1`. The location cannot be changed after a dataset is created.

Leave **Staging dataset ID** blank to use the dataset name followed by `_staging`.

**Test connection** checks both datasets and their locations, and submits a dry-run query
to prove the service account may run jobs. Tables appear as
`project.dataset.<prefix><table>`.
