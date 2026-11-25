# seaweedfs-trino

Golden-file fixture

This repository is self-contained: it runs with plain Docker Compose and does not need
PipeCrate installed. `pipecrate.yaml` is the declared stack; the files under `deploy/`,
`scripts/` and `docs/` are generated from it.

## Quick start

```bash
./scripts/init-env.sh   # create .env with local dev credentials (never commit it)
./scripts/validate.sh   # check the Compose configuration
./scripts/up.sh         # start all services and wait until healthy
./scripts/status.sh     # inspect state and health
./scripts/down.sh       # stop (data volumes are kept)
```

## Stack

| Module | Kind | Mode |
|---|---|---|
| SeaweedFS | service | selfHosted |
| Trino | service | selfHosted |

See [docs/architecture.md](docs/architecture.md) and [docs/operations.md](docs/operations.md).

> This README is yours: PipeCrate wrote it once and will not overwrite it.
