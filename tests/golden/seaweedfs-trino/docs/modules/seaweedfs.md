# SeaweedFS

S3-compatible object storage (Apache-2.0). It holds landing files and, once the
lakehouse modules exist, Iceberg data files. It is the default runnable `object.storage`
provider, because MinIO no longer publishes official images (see the MinIO page).

- Image: `chrislusf/seaweedfs:4.52` (pinned; override with `modules.seaweedfs.config.image`)
- Runtime: one all-in-one container (`weed server -s3`: master, volume, filer and S3
  gateway). It reports healthy only after the configured buckets exist.
- S3 endpoint: `http://127.0.0.1:8333` (path-style addressing, any region such as `us-east-1`)
- Data: named volume `seaweedfs-data` (kept by `down`; deleted only by `down --volumes`)
- Credentials: `SEAWEEDFS_S3_ACCESS_KEY` / `SEAWEEDFS_S3_SECRET_KEY` in `.env`

## Buckets

The buckets in `buckets` (default `bronze`, `silver`, `gold`) are created on every start
if they are missing. Removing a name from the list does **not** delete the bucket or its
data.

## Using it

```bash
# AWS CLI (any S3 client works the same way)
export AWS_ACCESS_KEY_ID=$(grep SEAWEEDFS_S3_ACCESS_KEY .env | cut -d= -f2)
export AWS_SECRET_ACCESS_KEY=$(grep SEAWEEDFS_S3_SECRET_KEY .env | cut -d= -f2)
aws --endpoint-url http://127.0.0.1:8333 s3 ls
aws --endpoint-url http://127.0.0.1:8333 s3 cp data.csv s3://bronze/raw/data.csv
```

Python (boto3): `boto3.client("s3", endpoint_url="http://127.0.0.1:8333",
region_name="us-east-1", aws_access_key_id=..., aws_secret_access_key=...)`.

## Limitations

- Single node, single disk: no replication or high availability (dev sizing).
- One admin identity. Scoped per-service keys (read-only for BI, read/write for Spark)
  are planned together with access control.
- Anonymous requests are rejected. The port is bound to loopback only.
