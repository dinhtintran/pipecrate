### Google service account key {#google-key}

Google Sheets, Google Analytics 4, BigQuery and Google Cloud Storage sign in with a
**service account**: a Google account for programs, with an address such as
`pipecrate@my-project.iam.gserviceaccount.com`. One key can serve all of them.

1. Open the [Google Cloud console](https://console.cloud.google.com/) and choose a project
   at the top, or create one (**New project**).
2. **Turn on the APIs** the source needs: open **APIs & Services**, **Library**, search
   for each API and press **Enable**.

   | Used for | API to enable |
   |---|---|
   | Google Sheets | Google Sheets API |
   | Google Analytics 4 | Google Analytics Data API **and** Google Analytics Admin API |
   | BigQuery | BigQuery API |
   | Cloud Storage | Cloud Storage API (on by default) |

3. Open **IAM & Admin**, **Service accounts**, and press **Create service account**. Give it
   a name such as `pipecrate`, press **Create and continue**, skip the optional roles, and
   press **Done**.
4. Open the new service account, then the **Keys** tab. Press **Add key**, **Create new
   key**, choose **JSON** and press **Create**. The browser downloads a `.json` file.
5. In PipeCrate, choose that file in the **Service account key (JSON)** field, or press
   **Paste** and paste its contents.

> [!IMPORTANT]
> The APIs must be enabled in the **same project as the key**: the project ID is the part
> after `@` in the service account's address. Enabling an API takes a minute to apply.

> [!WARNING]
> The key file works like a password. Do not email it or put it in a shared folder. After
> PipeCrate saves it (encrypted), delete the downloaded copy or keep it in a password
> manager.

> [!NOTE]
> If Google says **Service account key creation is disabled**, your organization blocks
> keys with the policy `iam.disableServiceAccountKeyCreation` (on by default for
> organizations created since 2024). An organization policy administrator must allow it
> for this project.

### Google Sheets (preview) {#source-google-sheets}

Each tab of a spreadsheet becomes a table. One source serves every spreadsheet shared with
the service account.

> [!NOTE]
> Google Sheets and Google Analytics 4 are previews, off by default. To turn them on, set
> `PIPECRATE_GOOGLE_SHEETS_ENABLED=true` in `deploy/.env` and run `./deploy/install.sh`
> again.

1. **Create a key** with the **Google Sheets API** enabled: see
   [Google service account key](#google-key).
2. **Add the source:** open **Sources**, **Add source**, **Google Sheets**, choose or paste
   the key and press **Create source**. Saving signs in and shows the service account's
   address.
3. **Share each spreadsheet** with that address. See below.
4. **Create a connection:** choose the source, paste the spreadsheet's link and press
   **Load tabs**, then pick tabs and their options (see
   [Spreadsheet options](#spreadsheet-options)).

#### Share a spreadsheet with the service account {#sheets-share}

1. Open the spreadsheet in Google Sheets and press **Share** (top right).
2. Paste the service account's address, such as
   `pipecrate@my-project.iam.gserviceaccount.com`.
3. Choose **Viewer**, untick **Notify people** (a service account has no mailbox), and
   press **Share**.
4. Copy the spreadsheet's link from the address bar. It looks like
   `https://docs.google.com/spreadsheets/d/1AbC…/edit`.

> [!IMPORTANT]
> An Excel file stored in Google Drive is not a Google Sheet, and Google cannot read it as
> one. Open it and choose **File**, **Save as Google Sheets** first, then share the new
> sheet.

Numbers are read as numbers (not as displayed, so `1.234.567 ₫` is `1234567`), and dates
as they are displayed. Each API response may be up to 5 MiB.

### Google Analytics 4 (preview) {#source-ga4}

Loads daily reports of GA4 properties. Turned on together with Google Sheets
(`PIPECRATE_GOOGLE_SHEETS_ENABLED=true`).

> [!IMPORTANT]
> Three things must be in place, or GA4 refuses every request:
> 1. the **Google Analytics Data API** and **Google Analytics Admin API** are enabled in the
>    key's Google Cloud project;
> 2. the service account is a **Viewer** of each GA4 property;
> 3. you use the **property ID** (a number), not the measurement ID (`G-…`).

1. **Create a key** with both Analytics APIs enabled: see
   [Google service account key](#google-key).
2. **Add the service account to each GA4 property.** See below.
3. **Add the source:** open **Sources**, **Add source**, **Google Analytics 4**, choose or
   paste the key and press **Create source**.
4. **Read the test.** It shows three checks; each failure names the step to fix:

   | Check | When it fails |
   |---|---|
   | Sign in to Google | The key was deleted or is not a service account key |
   | GA4 properties shared with the key | Step 2 is missing, or the Admin API is off (the message names it) |
   | Read reports | The Data API is off, or the property's access was removed |

5. **Create a connection** and choose the property from the list. See
   [Choose the property and reports](#ga4-property).

#### Add the service account to a GA4 property {#ga4-share}

You need the **Administrator** role on the property (or its account) to add users.

1. Open [Google Analytics](https://analytics.google.com/) and choose the property in the
   selector at the top left.
2. Press **Admin** (the gear at the bottom left).
3. Under **Property settings**, open **Property access management**.
4. Press **+** (top right), then **Add users**.
5. Enter the service account's address, untick **Notify new users by email**, choose the
   **Viewer** role, and press **Add**.

> [!TIP]
> To give access to every property of an account at once, do the same in **Account
> settings**, **Account access management**. Back in PipeCrate, press **Test connection**
> on the source: the properties appear within a few minutes.

#### Choose the property and reports {#ga4-property}

In the connection form, the property list shows every property shared with the key, as
*Property (Account)*. If the list is empty, the property box asks for an ID instead:

- Find it in GA4: **Admin**, **Property settings**, **Property details**, **Property ID**
  at the top right. It is a number such as `123456789`.
- It is **not** the measurement ID `G-XXXXXXX` (from **Data streams**) and not the account
  ID.

Then pick reports. Each becomes a table with one row per day and dimension:

| Report | Dimensions | Main metrics |
|---|---|---|
| `daily_overview` | date | sessions, users, new and active users, page views, engagement, key events, revenue |
| `traffic_sources` | date, source, medium, campaign | sessions, users, engaged sessions, key events, revenue |
| `pages` | date, page path, page title | page views, users, engagement time |
| `events` | date, event name | event count, users |
| `devices` | date, device category, operating system, browser | sessions, users |
| `locations` | date, country, region, city | sessions, users |

- **Load from** sets the first day per report. Empty: the last 365 days.
- **Add custom report** builds your own table: name it, then choose dimensions (up to 8,
  besides date) and metrics (1 to 10) from the property. GA4 checks the combination when
  you save, and names any field that cannot be combined.
- **Upsert by day** loads new days and the last two days again on each run, because GA4
  keeps updating recent days; the numbers end up the same as in GA4. **Replace** reloads
  every day from the start date.

> [!NOTE]
> GA4 applies thresholds and sampling to some reports, so very small numbers (such as a
> city with two users) can be missing, as in the GA4 interface.

### Spreadsheet options {#spreadsheet-options}

Google Sheets, Excel and CSV are read whole on each run. Each tab (or Excel sheet; a CSV
file has one table, `data`) becomes a table. When you create the connection, each tab has:

- **How to sync:** **Replace** rebuilds the table on each run. **Update by key** adds new
  rows and replaces rows whose key already exists; choose the **key column** (such as an
  order number).
- **Start cell:** where the column names are. PipeCrate suggests the first row with text;
  use, for example, `A3` when two title rows come first, or `B2` to skip a column.
- **Values:** **Text as is** keeps every value as text. **Detect** turns columns whose
  values are all numbers into numbers and all dates into dates, reading dates such as
  `02/11/2026` day first (31/12) or month first (12/31); ISO dates such as `2026-11-02`
  are always understood. Codes such as `001` stay text so their zeros are kept.

> [!IMPORTANT]
> With **Update by key**, every row needs a value in the key column: a run stops and names
> the row otherwise. Keep each key once in the tab; when a key repeats, only one of its
> rows is kept.

Column names come from the header row, made SQL-safe (`Mã đơn` becomes `ma_don`); they
must be unique. Limits: 256 columns, 100,000 data rows.

### Excel Upload {#source-excel}

An `.xlsx` workbook up to 5 MiB; every sheet is a table. Whole numbers lose their `.0`,
dates are written as `2026-11-30` (with the time when there is one), and empty trailing
columns are ignored.

> [!NOTE]
> Older `.xls` files are not read: open them in Excel and save as `.xlsx` first.

See [Spreadsheet options](#spreadsheet-options) for the choices in the connection, and
[Replace an uploaded file](#replace-an-uploaded-file) to load a new version.

### CSV Upload {#source-csv}

A UTF-8 file up to 5 MiB with a comma, semicolon or tab delimiter. The first row holds the
column names, and every row must have as many cells as the header (a different count
usually means broken quoting).

> [!TIP]
> Excel's **Save as CSV** may not use UTF-8, which breaks accents such as `ữ`. Choose
> **CSV UTF-8 (Comma delimited)** in Excel, or upload the `.xlsx` with Excel Upload instead.

#### Replace an uploaded file

Edit the source, choose the new file, press **Save changes**, and run the same connection.
PipeCrate keeps the saved file encrypted and uses it on scheduled runs too.
