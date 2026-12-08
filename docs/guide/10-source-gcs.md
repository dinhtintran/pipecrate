## Google Cloud Storage files {#source-gcs}

Read CSV, Parquet, JSONL and `.xlsx` files directly from a Cloud Storage bucket. Each folder
and glob pattern becomes one table; the source uses the Google service account key you
provide.

### Give PipeCrate read access

Grant the service account **Storage Object Viewer** on the bucket or folder. This role allows
listing and reading objects without changing them. The Cloud Storage API must be enabled in
the Google Cloud project associated with the key. See [Google service account key](#google-key)
for creating and sharing a key.

### Add the source and choose files

1. Open **Sources**, press **Add source**, and choose **Google Cloud Storage files**.
2. Enter the bucket and optional base folder, then upload or paste the service account JSON
   key.
3. Create a connection and enter a relative pattern, such as `orders/*.csv` or
   `daily/2026-*/orders-*.parquet`.
4. PipeCrate discovers one table containing all matching files. Keep their columns compatible
   and use one file format per pattern.

### Sync files

- **Replace** reads all matching files and rebuilds the table each run.
- **Append new or changed files** tracks object modification time. Later runs pick up new
  objects and objects with a newer modification time. If an existing file changes, its rows
  are appended again.
- **Run full reload** rereads the complete pattern and replaces the table.

Supported suffixes are `.csv`, `.parquet`, `.jsonl` and `.xlsx`. Excel reads the active sheet
from each workbook. Files are streamed from the bucket, so the 5 MiB upload limit does not
apply.
