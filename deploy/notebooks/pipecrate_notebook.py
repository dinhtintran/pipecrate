"""Helpers of PipeCrate notebooks, loaded in every Python kernel.

- sql(query) runs a read-only query on the lakehouse and returns a pandas DataFrame.
  Kernels cannot reach the SQL engine themselves: the query goes to the PipeCrate app,
  which runs it with the notebook's read-only access.
- DataFrames are shown as PipeCrate tables (the TABLE_MIME output) instead of HTML.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import warnings

APP_URL = os.environ.get("PIPECRATE_URL", "http://pipecrate:8000").rstrip("/")
TABLE_MIME = "application/vnd.pipecrate.table+json"
DISPLAY_ROWS = 1000
_session = {"token": ""}


class SqlError(Exception):
    """The lakehouse refused or could not run a query."""


def _configure(token: str) -> None:
    """Called by the app right after it starts this kernel."""
    _session["token"] = token


def sql(query: str, schema: str | None = None):
    """Run a read-only SQL query on the lakehouse and return a pandas DataFrame.

    `schema` lets the query name tables without their schema, e.g. sql("SELECT * FROM
    orders", schema="raw"). Large results are cut (a warning says so); filter or
    aggregate in SQL to bring back less data.
    """
    import pandas as pd

    if not _session["token"]:
        raise SqlError("This Python session is not connected to PipeCrate. "
                       "Restart Python from the notebook toolbar.")
    request = urllib.request.Request(
        f"{APP_URL}/api/kernel/sql", method="POST",
        data=json.dumps({"sql": query, "schema": schema}).encode(),
        headers={"Content-Type": "application/json", "X-PipeCrate-Client": "notebook",
                 "Authorization": f"Bearer {_session['token']}"})
    try:
        with urllib.request.urlopen(request, timeout=400) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SqlError(_problem(exc)) from None
    except urllib.error.URLError as exc:
        raise SqlError(f"PipeCrate could not be reached: {exc.reason}") from None
    names = [c["name"] for c in data["columns"]]
    frame = pd.DataFrame(data["rows"], columns=names)
    for index, column in enumerate(data["columns"]):
        frame.isetitem(index, _typed(frame.iloc[:, index], column["type"]))
    if data["truncated"]:
        warnings.warn(f"Only the first {len(frame):,} rows were returned. Filter or "
                      "aggregate in SQL to work with less data.", stacklevel=2)
    return frame


def _problem(exc: urllib.error.HTTPError) -> str:
    try:
        detail = json.load(exc).get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, dict):
        where = f" (line {detail['line']}, column {detail['column']})" \
            if detail.get("line") else ""
        return f"{detail.get('message', 'Query failed.')}{where}"
    return str(detail or f"Query failed (HTTP {exc.code}).")


def _typed(values, trino_type: str):
    """Values come as JSON; give dates, timestamps and numbers their pandas types."""
    import pandas as pd

    kind = trino_type.split("(")[0]
    if kind == "date" or kind == "timestamp":
        return pd.to_datetime(values, errors="coerce", utc="with time zone" in trino_type)
    if kind in ("decimal", "real", "double"):
        return pd.to_numeric(values, errors="coerce")
    if kind in ("tinyint", "smallint", "integer", "bigint") and values.isna().any():
        return values.astype("Int64")
    return values


def table(frame) -> dict:
    """The TABLE_MIME form of a DataFrame or Series: the first DISPLAY_ROWS rows."""
    import pandas as pd

    if isinstance(frame, pd.Series):
        frame = frame.to_frame()
    if not isinstance(frame.index, pd.RangeIndex) or frame.index.name is not None:
        frame = frame.reset_index()
    shown = frame.head(DISPLAY_ROWS)
    data = json.loads(shown.to_json(orient="values", date_format="iso", default_handler=str))
    return {"columns": [{"name": str(name), "type": str(kind)}
                        for name, kind in shown.dtypes.items()],
            "rows": data, "rowCount": len(frame), "truncated": len(frame) > DISPLAY_ROWS}


def setup() -> None:
    """Show DataFrames and Series as PipeCrate tables."""
    from IPython import get_ipython
    from IPython.core.formatters import JSONFormatter
    from traitlets import Unicode

    shell = get_ipython()
    if shell is None:
        return

    class TableFormatter(JSONFormatter):
        format_type = Unicode(TABLE_MIME)

    formatter = TableFormatter(parent=shell.display_formatter)
    shell.display_formatter.formatters[TABLE_MIME] = formatter
    import pandas as pd

    formatter.for_type(pd.DataFrame, table)
    formatter.for_type(pd.Series, table)
