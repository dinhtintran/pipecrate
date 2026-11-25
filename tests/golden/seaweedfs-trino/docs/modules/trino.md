# Trino

Trino is the project's SQL endpoint. BI tools (Power BI, Tableau, DBeaver, Superset, and
others) and SQL clients connect to it. It is a query engine, not a dashboard application.

- Image: `trinodb/trino:484` (pinned; override with `modules.trino.config.image`)
- Runtime: one long-running coordinator container (single node, dev sizing)
- Endpoint: `http://127.0.0.1:8080` by default (`modules.trino.config.ports.http`)

## Catalogs

| Catalog | Purpose | Status |
|---|---|---|
| `tpch` | Built-in TPC-H sample data for smoke tests | Always generated |
| `iceberg` | Lakehouse tables in object storage | Not available yet: needs an Iceberg catalog module. Setting `lakehouse.enabled: true` is rejected by validation until one exists. |

## Smoke test

```bash
docker compose --project-name <project> --project-directory deploy/compose \
  -f deploy/compose/compose.yaml exec trino trino --execute "SELECT count(*) FROM tpch.tiny.nation"
# "25"
```

## Connecting a BI client

- Host `127.0.0.1`, port `8080`, any user name, no password (dev only).
- JDBC URL: `jdbc:trino://127.0.0.1:8080/tpch/tiny`

## Limitations

- **No authentication in dev.** The port is bound to loopback only. Before exposing Trino
  beyond your machine, configure TLS plus an authentication method and access control.
  PipeCrate does not generate those yet.
- Single node; not sized for production workloads.

## Upgrading

Trino is stateless here (no data volumes), so changing `image` and running
`./scripts/deploy-component.sh trino` is safe. Check the Trino release notes for catalog
property changes first.
