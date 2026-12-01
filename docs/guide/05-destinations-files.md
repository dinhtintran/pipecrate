### Amazon S3 {#destination-s3}

Writes Parquet files to an S3 bucket, or to S3-compatible storage such as MinIO or
Cloudflare R2.

1. **Create the bucket** in the AWS console (**S3**, **Create bucket**) and note its
   region, such as `ap-southeast-1`.
2. **Create access keys** for PipeCrate (see below).
3. **Add the destination:** enter the bucket, region, an optional bucket prefix, the dataset
   folder (default `raw`) and the keys. For S3-compatible storage, also enter its endpoint
   (such as `https://minio.example.com:9000`) and the region it expects (R2: `auto`).
4. **Test connection** lists the dataset folder, which can be empty.

#### Access keys and permissions {#s3-keys}

1. In **IAM**, **Users**, press **Create user** (no console access needed).
2. Attach this policy (**Add permissions**, **Create inline policy**, **JSON**), replacing
   `my-bucket` and `pipecrate`:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "s3:ListBucket",
        "Resource": "arn:aws:s3:::my-bucket"},
       {"Effect": "Allow",
        "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject",
                   "s3:AbortMultipartUpload"],
        "Resource": "arn:aws:s3:::my-bucket/pipecrate/*"}
     ]
   }
   ```

3. Open the user, **Security credentials**, **Create access key**, choose **Application
   running outside AWS**, and copy the **Access key ID** and **Secret access key**.

> [!WARNING]
> AWS shows the secret access key only once. Copy it into PipeCrate before closing the
> page. For temporary credentials, also enter the **Session token**, and enter all three
> values again when they rotate.

#### Where the files go

Each table is a folder of Parquet files:
`s3://bucket/prefix/dataset_folder/<prefix><table>/`. PipeCrate also keeps its run state in
the dataset folder, so use a folder only PipeCrate writes to.

> [!NOTE]
> **Replace** deletes the table's files, then writes the new ones: readers can see an
> empty or partial table while a run is going. Retry a failed run to rebuild it.

### Google Cloud Storage {#destination-gcs}

Writes Parquet files to a Cloud Storage bucket, like Amazon S3.

1. **Create a key**: see [Google service account key](#google-key). It can be the same
   service account as for Google Sheets.
2. **Create the bucket:** **Cloud Storage**, **Buckets**, **Create**.
3. **Grant access:** open the bucket, **Permissions**, **Grant access**. Paste the service
   account's address as the principal, choose **Storage Object Admin**, and press
   **Save**.
4. **Add the destination:** enter the bucket, an optional prefix and the dataset folder,
   and choose or paste the key.
5. **Test connection** lists the folder (it can be empty).

Files land in `gs://bucket/prefix/dataset_folder/<prefix><table>/`. **Replace** or **Append
new rows**, as for Amazon S3.

### Azure Data Lake Storage {#destination-adls}

Writes Parquet files to ADLS Gen2 or any Azure Blob Storage container.

1. **Create the storage account** (Azure portal, **Storage accounts**, **Create**). For
   ADLS Gen2, tick **Enable hierarchical namespace** on the **Advanced** tab; plain Blob
   Storage works too.
2. **Create the container:** open the account, **Data storage**, **Containers**,
   **+ Container**.
3. **Choose how PipeCrate signs in** (see below): the account key, or a service principal.
4. **Add the destination:** enter the storage account name, the container, an optional
   folder prefix and the dataset folder, then the key or the service principal.
5. **Test connection** lists the folder.

Files land in `container/prefix/dataset_folder/<prefix><table>/`. **Replace** or **Append
new rows**, as for Amazon S3.

#### Account key {#adls-key}

Open the storage account, **Security + networking**, **Access keys**, press **Show** next to
**key1**, and copy the **Key**.

> [!WARNING]
> The account key gives full access to the whole storage account. Prefer a service
> principal limited to one container when the account holds other data. If the account
> has **Allow storage account key access** turned off, only a service principal works.

#### Service principal

1. Register an app and create a client secret: see
   [Microsoft Entra app and client secret](#entra-app).
2. Open the **container**, **Access Control (IAM)**, **Add**, **Add role assignment**.
   Choose **Storage Blob Data Contributor**, then **Members**, **Select members**, search
   for the app's name, and press **Review + assign**.

> [!NOTE]
> A new role assignment can take a few minutes to apply. If the storage account's
> **Networking** allows only selected networks, add the public IP of the machine that
> runs PipeCrate.

### Microsoft Fabric Lakehouse {#destination-fabric}

PipeCrate writes **Delta tables** straight into a Lakehouse in OneLake. Fabric recognises
them as Lakehouse tables, so they work at once in the SQL analytics endpoint, notebooks and
Power BI (Direct Lake). No Microsoft driver is needed. **Replace**, **Append** and
**Upsert** (a Delta merge on the key) all work.

1. **Create the Lakehouse:** in the Fabric workspace, **New item**, **Lakehouse**, and tick
   **Lakehouse schemas**.
2. **Register an app** and create a client secret: see
   [Microsoft Entra app and client secret](#entra-app).
3. **Let service principals in** (a Fabric administrator does this once): open **Settings**
   (gear), **Admin portal**, **Tenant settings**:
   - under **Developer settings**, turn on the setting that lets service principals use
     Fabric APIs (named *Service principals can use Fabric APIs*, or *Service principals
     can call Fabric public APIs* in newer tenants), for the whole organization or a
     security group that contains the app;
   - under **OneLake settings**, keep *Users can access data stored in OneLake with apps
     external to Fabric* on.
4. **Give the app access to the workspace:** open the workspace, **Manage access**, **Add
   people or groups**, search for the app's name, choose **Contributor**, and press
   **Add**.
5. **Add the destination** (see the fields below) and press **Test connection**. It signs
   in and lists the Lakehouse tables.

| Field | What to enter |
|---|---|
| Workspace | The workspace name without spaces, or its ID |
| Lakehouse | The Lakehouse name or its ID |
| Schema | `dbo`, or another schema of the Lakehouse (lowercase) |
| Tenant ID, Client ID, Client secret | From the app registration |

> [!TIP]
> The IDs are in the address bar when the Lakehouse is open:
> `app.fabric.microsoft.com/groups/<workspace ID>/lakehouses/<lakehouse ID>`. IDs keep
> working when someone renames the workspace or Lakehouse.

Tables land in `Tables/<schema>/<prefix><table>`. PipeCrate keeps its run state in the
`_dlt_loads`, `_dlt_pipeline_state` and `_dlt_version` folders next to them.

> [!IMPORTANT]
> Fabric lists the `_dlt_*` folders as **Unidentified**. Leave them: they hold the cursors
> that tell the next run where to continue. Deleting them makes the next run load
> everything again.

The Fabric **Warehouse** is not a destination: loading it needs Microsoft's ODBC driver. To
use the data there, query the Lakehouse tables from the Warehouse.

### Microsoft Entra app and client secret {#entra-app}

Azure Data Lake Storage and Microsoft Fabric can sign in as an app registration (a
*service principal*).

1. Open the [Azure portal](https://portal.azure.com/), **Microsoft Entra ID**, **App
   registrations**, and press **New registration**.
2. Name it `pipecrate`, keep **Accounts in this organizational directory only**, and press
   **Register**.
3. On the app's **Overview**, copy the **Application (client) ID** and the **Directory
   (tenant) ID** into the form's **Client ID** and **Tenant ID**.
4. Open **Certificates & secrets**, **Client secrets**, **New client secret**. Choose an
   expiry and press **Add**.
5. Copy the secret's **Value** into the form's **Client secret**.

> [!WARNING]
> Copy the **Value** column, not the **Secret ID**, and do it right away: Azure hides the
> value when you leave the page. If it is lost, create a new secret.

> [!IMPORTANT]
> A client secret expires (6 months to 2 years). Note the date: when it passes, every run
> fails at sign-in. Create a new secret and paste it into the destination before then.
