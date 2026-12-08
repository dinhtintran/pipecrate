## Amazon S3 files {#source-s3}

Read CSV, Parquet, JSONL and `.xlsx` files directly from an S3 bucket or an S3-compatible
service. PipeCrate uses dlt's filesystem source; it lists objects using your credentials and
streams rows into the selected destination.

### Give PipeCrate read access {#source-s3-keys}

Create an access key with `s3:ListBucket` on the bucket and `s3:GetObject` on the folder you
want to read. Do not grant write or delete access. For temporary AWS credentials, enter the
session token along with the access key and secret key.

For an S3-compatible service, also enter its HTTP(S) endpoint. Use an endpoint reachable from
the PipeCrate worker container, not from your browser.

### Add the source and choose files

1. Open **Sources**, press **Add source**, and choose **Amazon S3 files**.
2. Enter the bucket, optional base folder, region and credentials, then save. **Test
   connection** checks that PipeCrate can list the location and read an object when one is
   present.
3. Create a connection and enter a folder and glob relative to the configured base folder,
   such as `orders/*.csv` or `daily/2026-*/orders-*.parquet`.
4. PipeCrate discovers one table for the pattern. Every matching file is read into that
   table, so use files with compatible columns and the same format.

### Sync files

- **Replace** reads every matching file and rebuilds the table on each run.
- **Append new or changed files** uses each object's last-modified time. A first run loads
  all matching files; later runs load newly added files and files whose modification time has
  advanced. Rows from an updated file are appended again, so use Replace when you need the
  table to reflect the current contents of every object.
- **Run full reload** reads the complete pattern and replaces the table, resetting the file
  cursor.

Supported suffixes are `.csv`, `.parquet`, `.jsonl` and `.xlsx`. Each Excel workbook's active
sheet is read, with its first row as the header. There is no upload-size cap because files are
read from storage in chunks.
