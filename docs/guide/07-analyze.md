## SQL {#sql}

The **SQL** page queries the lakehouse with Trino's SQL dialect.

- **Explorer:** the left side lists schemas, tables and columns. A tag before each column
  shows its kind (`123` numbers, `abc` text, `date` dates and times).
  - Point at a table: the eye shows its first 100 rows, **+** inserts its name.
  - Clicking a column inserts its name into the query.
  - Staging and bookkeeping tables are hidden.
- **Editor:** SQL is coloured as you type, with line numbers.
  - Table and column names are suggested as you type (after `raw.`, the tables of `raw`).
    Tab or Enter accepts a suggestion.
  - **Format** (Shift+Alt+F, ⇧⌥F on a Mac) lays out the SQL, or only the selected text,
    with keywords in capitals.
  - Ctrl+/ (⌘+/) comments lines out; Ctrl+F (⌘+F) searches.
  - Drag the bar under the editor to make it taller or shorter.
- **Run:** press **Run**, or Ctrl+Enter (⌘+Enter on a Mac).
  - When the editor holds several statements separated by `;`, the one under the cursor
    is tinted, and only that one runs. The green arrow beside it runs it too.
  - When text is selected, only the selection runs.
  - **Schema** lets you write `shop_orders` instead of `raw.shop_orders`.
- **Results:**
  - At most 1,000 rows are returned, 100 per page (the pager under the rows changes
    pages and the page size). Add a `LIMIT` or a filter to see other rows.
  - A query stops after 5 minutes.
  - **CSV** saves the rows shown.
- **Errors** show the line and column in the editor, and the cursor jumps there; **Show in
  the editor** goes back to it.
- **Saved queries:**
  - **Save…** names the query.
  - Open saved queries from the list at the top. Each has its own address
    (`/sql/<id>`), so it can be bookmarked.
  - The unsaved query you are typing is kept in this browser.
- **Read-only:** the editor can read tables but not change them. Trino rejects
  `INSERT`, `DROP` and similar statements from the editor. To create a table from a
  query, use a [transformation](#transformations).

> [!NOTE]
> The SQL page reads the built-in **Lakehouse** only. Query other destinations (BigQuery,
> PostgreSQL, Fabric, …) with their own tools.

## Notebooks {#notebooks}

A notebook is a page of **cells**. Each cell is SQL or Python, and keeps its last result
under it.

- **New notebook** on the **Notebooks** page creates one and opens it. Click the name to
  rename it. Changes are saved automatically ("All changes saved" at the top).
- **Cells:**
  - **+ SQL** and **+ Python** in the toolbar add a cell at the end; point between two
    cells to add one there. Point at a cell for its tools: format, move up or down, and
    delete (**Undo** brings it back).
  - The round button beside a cell, or Ctrl+Enter (⌘+Enter), runs it. Shift+Enter runs it
    and moves to the next one. **Run all** runs every cell from the top and stops at the
    first error.
  - Code is coloured and table names are suggested, as on the SQL page. **Format**
    (Shift+Alt+F) lays out SQL, or Python with the Ruff formatter; Python with a syntax
    error is left as it is, and the message says where the error is.
  - The tables list works as on the SQL page: **Preview** adds a cell that shows the
    table, and clicking a column inserts its name into the cell you were editing.
- **SQL cells** work like the SQL editor: read-only, at most 1,000 rows, and an optional
  default schema per cell.
- **Python cells:**
  - `sql("SELECT ...")` returns a pandas DataFrame of the lakehouse, up to 100,000 rows.
    Add `schema="raw"` to name tables without their schema.
  - Variables stay from one cell to the next. `pd` (pandas) is already imported;
    NumPy, pyarrow and matplotlib are installed.
  - A DataFrame on the last line of a cell shows as a table (first 1,000 rows).
    matplotlib charts show as images.
  - **Stop** interrupts a running cell. **Restart Python** clears all variables.
  - Python stops after an hour without use. The next cell starts it again and says that
    earlier variables are gone; run the cells above again.
  - Each person has their own Python session per notebook, even in a shared notebook.
  - Python can read the lakehouse but not change it, and it cannot reach the platform's
    databases or storage directly. Files it writes stay in the notebook working folder
    (the `notebook-files` volume).
- **Clear outputs** removes every result, for instance before sharing or when the
  notebook gets too large to save.

## Transformations {#transformations}

A transformation turns loaded data into a new table: a SQL query, and where to save its
result. Use it to clean, join or summarise tables so that people (and notebooks) can work
from one tidy table.

- **New transformation** on the **Transformations** page opens the editor:
  - **Query:** a `SELECT`. Name tables with their schema, for example `raw.shop_orders`.
    **Preview** (or Ctrl+Enter, ⌘+Enter) shows the first 100 rows and changes nothing.
    The editor colours SQL, suggests table names and has **Format**, as on the SQL page.
  - **Result table:** a schema and a table name. The schema is created if missing. It
    cannot be the schema that connections load into (`raw` by default); `mart` is a good
    choice.
  - **How each run writes it:**

    | Choice | What a run does |
    |---|---|
    | Replace the table | Rebuilds it from the query. Readers keep seeing the old table until the new one is ready |
    | Add to the table | Adds the rows the query returns. The first run creates the table |
    | Update by key | Adds new rows and replaces rows whose key already exists. Pick the key column(s); the query must return one row per key |

  - **When to run:** only when you press **Run now**, repeatedly, at set times (the same
    choices as connections), and optionally **after a connection**: it then runs every
    time that connection finishes loading successfully, so the result follows fresh data.
    When several loads finish before it starts, it runs once.
- **Runs** appear in **Runs** and on the transformation's page, with the log and the
  number of rows written. **Cancel run** stops the query. A table being replaced keeps
  its previous content.
- **Errors** name the problem and the line and column of your query. Failure messages
  (email, Slack, Telegram) work as for connections: one when it starts failing, one when
  it works again.
- **Pause** stops scheduled runs and runs after a connection. Run now still works.
- **Delete** removes the transformation and its history. The table it wrote stays in the
  lakehouse.
- Each run executes the whole query, and a run stops after an hour.
- Query the result like any table, in the **SQL** page or with `sql()` in a notebook.

## Dashboards {#dashboards}

A dashboard puts charts, numbers and tables from your lakehouse tables on one page, for
people who do not write SQL.

- **Create dashboard** on the **Dashboards** page makes one and opens it. **Rename** gives it
  a name and a short description.
- **Add tile** opens the tile editor, with a live preview on the right:
  - **Type:** bar, line, area, pie, number, table or text (a note for readers).
  - **Data from a table:** pick the table, the column for the horizontal axis (or the pie's
    slices), how to group dates (day, week, month, quarter, year), an optional **Split by**
    column, and the values to show, such as *Sum of revenue* or *Count rows*.
  - **Data from SQL:** write a query. Charts use the first column as the axis and the
    number columns as values.
  - **Largest first** sorts bars and pie slices by value; **Stacked** stacks split bars or
    areas; **Numbers as** shows values as numbers or percents.
  - **Width** places the tile on a 12-column grid: a quarter, a third, half, two thirds or
    the full width.
- **On the dashboard**, hover a tile for its tools: show a chart as a table, edit, move it
  earlier or later, or delete it.
- **Fresh numbers:** a tile keeps its last result for 15 minutes, and every successful
  connection or transformation run clears it, so a dashboard follows new data. **Refresh**
  reads everything again now. Each tile shows when it was updated.
- Tiles are read-only, like the SQL page, and read at most 5,000 rows. More than eight
  groups are folded into "Other" (five slices plus "Other" in a pie).
