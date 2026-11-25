# PostgreSQL

Shared metadata database for platform services: the Iceberg catalog and the orchestrator
store their state here. It is not meant for analytics data (that lives in the lakehouse).

- Image: `postgres:18.6-alpine` (pinned; override with `modules.postgres.config.image`)
- Added automatically: you rarely enable it yourself. When a selected module needs
  `metadata.db` and no provider is enabled, PipeCrate adds `postgres` and says why.
- Endpoint: `127.0.0.1:5432` (`modules.postgres.config.ports.postgres`; change it if a local
  PostgreSQL already uses 5432)
- Admin role: `pipecrate` (`adminUser`), password `POSTGRES_ADMIN_PASSWORD` in `.env`
- Data: named volume `postgres-data` (kept by `down`; deleted only by `down --volumes`)

## Databases

Each module that depends on `metadata.db` gets its own database, named after the module id
(dashes become underscores). Add more with `databases: [analytics_app]`. Missing databases
are created on every start, and the container reports healthy only after they exist.
Removing a name from the list never drops the database.

## Connecting

```bash
psql "postgresql://pipecrate:$(grep POSTGRES_ADMIN_PASSWORD .env | cut -d= -f2)@127.0.0.1:5432/postgres"
```

## Limitations

- `adminUser` and the password are applied only when the data volume is first created.
  Changing them later requires changing the role inside PostgreSQL, or `down --volumes`
  (which deletes all data).
- Upgrading the image to another major version (18 to 19) needs `pg_upgrade` or a
  dump/restore; minor versions (18.6 to 18.7) are drop-in.
- Services connect with the admin role for now. Per-service roles with least privilege are
  planned together with access control.
- Single instance, no replication or backups (dev sizing). Back up with `pg_dumpall`.
