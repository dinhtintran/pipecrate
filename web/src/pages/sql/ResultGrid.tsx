import type { SqlColumn } from "../../api";

/** What the grid needs: SQL results and notebook tables both have it. */
type Grid = { columns: SqlColumn[]; rows: unknown[][] };

const NUMERIC = /^(tinyint|smallint|integer|bigint|real|double|decimal)/i;

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function csvCell(value: unknown): string {
  const s = text(value);
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/** Download the rows shown as a CSV file (built in the browser; nothing is re-run). */
export function downloadCsv(result: Grid, name: string) {
  const lines = [result.columns.map((c) => csvCell(c.name)).join(","),
                 ...result.rows.map((r) => r.map(csvCell).join(","))];
  const blob = new Blob([`﻿${lines.join("\r\n")}\r\n`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${name.replace(/[^\w.-]+/g, "_") || "query"}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export function ResultGrid({ result }: { result: Grid }) {
  if (result.columns.length === 0) {
    return <p className="muted pad grid-empty">The statement ran and returned no columns.</p>;
  }
  if (result.rows.length === 0) {
    return <p className="muted pad grid-empty">No rows match.</p>;
  }
  // Decimals arrive as text (to keep their precision); align them by their column's type.
  const numeric = result.columns.map((c) => NUMERIC.test(c.type));
  return (
    <div className="grid-scroll">
      <table className="table result-grid">
        <thead>
          <tr>
            <th className="num rownum" aria-label="Row" />
            {result.columns.map((c, i) => (
              <th key={i} title={c.type}>{c.name}<span className="col-type">{c.type}</span></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {result.rows.map((row, r) => (
            <tr key={r}>
              <td className="num rownum">{r + 1}</td>
              {row.map((v, c) => {
                const shown = text(v);
                return (
                  <td key={c} className={typeof v === "number" || numeric[c] ? "num"
                    : typeof v === "boolean" ? "bool" : ""}
                      title={shown.length > 40 ? shown.slice(0, 500) : undefined}>
                    {v === null ? <span className="null">NULL</span> : shown}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
