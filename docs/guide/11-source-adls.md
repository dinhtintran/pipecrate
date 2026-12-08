## Azure Data Lake Storage files {#source-adls}

Read CSV, Parquet, JSONL and `.xlsx` files directly from ADLS Gen2 or an Azure Blob Storage
container. One folder and glob pattern maps to one table.

### Give PipeCrate read access {#source-adls-keys}

Choose either an account key or an Entra ID service principal. For least-privilege access,
assign the service principal **Storage Blob Data Reader** on the container. It needs to list
and read blobs, but not write or delete them. Enter its tenant ID, application ID and client
secret in PipeCrate.

### Add the source and choose files

1. Open **Sources**, press **Add source**, and choose **Azure Data Lake Storage files**.
2. Enter the storage account, container, optional base folder and credentials.
3. Create a connection and enter a relative pattern, such as `orders/*.csv` or
   `daily/2026-*/orders-*.parquet`.
4. PipeCrate discovers one table for the pattern and combines all matching files. Keep their
   columns compatible and use one file format per pattern.

### Sync files

- **Replace** reads every matching file and rebuilds the table each run.
- **Append new or changed files** tracks blob modification time. Later runs pick up new blobs
  and blobs with a newer modification time. Rows from an updated blob are appended again.
- **Run full reload** rereads all matching files and replaces the table.

Supported suffixes are `.csv`, `.parquet`, `.jsonl` and `.xlsx`. Excel reads the active sheet
from each workbook. Files are streamed from storage rather than uploaded, so the 5 MiB upload
limit does not apply.
