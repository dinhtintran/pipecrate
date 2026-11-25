# MinIO

S3-compatible object storage. It holds landing files and, once the lakehouse modules
exist, Iceberg data files.

- Runtime: one long-running container, single drive (dev sizing)
- S3 API: `http://127.0.0.1:9000`; console: `http://127.0.0.1:9001`
- Data: named volume `minio-data` (kept by `down`; deleted only by `down --volumes`)
- Credentials: `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` in `.env`

## Image source (action required)

MinIO no longer publishes official container images. PipeCrate therefore ships **no
default image** and validation fails until you set one:

```yaml
modules:
  minio:
    enabled: true
    config:
      image: <registry>/<image>:<pinned-release-tag>
```

Options: build an image from the MinIO source at a pinned release, use an internal
mirror, or choose a third-party build you have reviewed. The health check runs
`mc ready local`, so the image must include `mc`.

## Limitations

- Single node, single drive: no erasure coding, no high availability.
- The root account is used directly; create scoped access keys before you share access.
- Buckets are not created automatically yet (planned with the lakehouse modules).
