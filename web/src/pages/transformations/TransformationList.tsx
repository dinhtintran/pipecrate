import { useCallback, useEffect, useState } from "react";
import { api, message, type TransformationInfo, type TransformMode } from "../../api";
import { at, go, isActive, RunBadge, usePolling, when } from "../../components";

export const MODE_LABEL: Record<TransformMode, string> = {
  overwrite: "Replace the table", append: "Add to the table", merge: "Update by key",
};

/** "Every hour · next Thu 26 Nov, 06:00", "After Shop to warehouse", "Paused" or "Manual". */
export function WhenSummary({ t }: { t: TransformationInfo }) {
  const manual = t.schedule.kind === "manual";
  return (
    <>
      {manual && !t.afterConnection && <span className="muted small">Manual</span>}
      {!manual && <span className="small">{t.scheduleText}</span>}
      {t.afterConnection && (
        <span className={`small${manual ? "" : " block muted"}`}>
          After <a href={`#/connections/${t.afterConnection.id}`}>{t.afterConnection.name}</a>
        </span>
      )}
      {t.paused ? <span className="badge small-badge">Paused</span>
        : !manual && t.nextRunAt && (
          <span className="muted small block">next {at(t.nextRunAt, t.timezone)}</span>
        )}
    </>
  );
}

export function TransformationList() {
  const [rows, setRows] = useState<TransformationInfo[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api.transformations().then(setRows).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);
  usePolling(load, !!rows?.some((t) => isActive(t.lastRun)), 3000);

  async function run(id: number) {
    setError("");
    try {
      await api.startTransformation(id);
      load();
    } catch (e) {
      setError(message(e));
    }
  }

  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1>Transformations</h1>
          <p className="muted">Turn loaded data into new tables with a SQL query. Each one
            writes its result to a table you can query, chart and share.</p>
        </div>
        <button className="primary" onClick={() => go("#/transformations/new")}>
          New transformation</button>
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No transformations yet</strong></p>
          <p>Write a SELECT over your loaded tables and choose where to save the result.</p>
          <button className="primary" onClick={() => go("#/transformations/new")}>
            New transformation</button>
        </section>
      ) : (
        <section className="card flush">
          <table className="table">
            <thead>
              <tr><th>Name</th><th className="hide-sm">When</th><th>Last run</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id}>
                  <td>
                    <a className="name-cell" href={`#/transformations/${t.id}`}>
                      <span>
                        <strong>{t.name}</strong>
                        <span className="muted small block">
                          <code>{t.target}</code> · {MODE_LABEL[t.mode]}
                        </span>
                      </span>
                    </a>
                  </td>
                  <td className="hide-sm"><WhenSummary t={t} /></td>
                  <td>
                    {t.lastRun ? <>
                      <RunBadge status={t.lastRun.status} />
                      <span className="muted small block">{when(t.lastRun.createdAt)}</span>
                    </> : <span className="muted small">Never run</span>}
                  </td>
                  <td className="actions-cell">
                    <button className="small-btn" disabled={isActive(t.lastRun)}
                            onClick={() => run(t.id)}>
                      {isActive(t.lastRun) ? "Running…" : "Run now"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
