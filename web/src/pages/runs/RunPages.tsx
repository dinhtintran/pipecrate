import { useCallback, useEffect, useRef, useState } from "react";
import { api, message, type RunInfo } from "../../api";
import { duration, isActive as active, RunBadge, rows, when } from "../../components";

function ownerName(run: RunInfo): string | null {
  return run.kind === "transformation" ? run.transformationName : run.connectionName;
}

function ownerLink(run: RunInfo): string {
  return run.kind === "transformation"
    ? `#/transformations/${run.transformationId}`
    : `#/connections/${run.connectionId}`;
}

const TRIGGER: Record<string, string> = { manual: "Run now", schedule: "Schedule" };

export function RunsTable({ runs, showConnection = false }: {
  runs: RunInfo[]; showConnection?: boolean;
}) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Run</th>{showConnection && <th>Name</th>}<th>Status</th>
          <th className="hide-sm">Started</th><th className="hide-sm">Duration</th>
          <th className="num">Rows</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.id} className="clickable" onClick={() => { window.location.hash = `#/runs/${r.id}`; }}>
            <td>
              <a href={`#/runs/${r.id}`}>#{r.id}</a>
              {r.fullReload && <span className="badge small-badge">Full reload</span>}
              {r.trigger === "schedule" && <span className="muted small block">scheduled</span>}
              {r.trigger === "connection" && <span className="muted small block">after its connection</span>}
            </td>
            {showConnection && (
              <td>
                {ownerName(r)}
                {r.kind === "transformation" && <span className="muted small block">Transformation</span>}
              </td>
            )}
            <td>
              <RunBadge status={r.status} />
              {r.error && r.status !== "succeeded" && (
                <span className={`small clamp block ${r.status === "failed" ? "error-text" : "muted"}`}
                      title={r.error}>{r.error}</span>
              )}
            </td>
            <td className="small hide-sm">{when(r.startedAt ?? r.createdAt)}</td>
            <td className="small hide-sm">{duration(r)}</td>
            <td className="num">{rows(r.rowsLoaded)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function RunList() {
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api.runs(undefined, 100).then(setRuns).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!runs?.some((r) => active(r))) return;
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, [runs, load]);

  return (
    <div className="page">
      <header className="page-head">
        <h1>Runs</h1>
        <p className="muted">Every sync, newest first, with its status, row counts and log.</p>
      </header>
      {error && <div className="banner error">{error}</div>}
      {runs === null ? <p className="muted">Loading…</p> : runs.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No runs yet</strong></p>
          <p>Open a connection and press <strong>Run now</strong>.</p>
        </section>
      ) : <section className="card flush"><RunsTable runs={runs} showConnection /></section>}
    </div>
  );
}

export function RunDetail({ id }: { id: number }) {
  const [run, setRun] = useState<RunInfo | null>(null);
  const [error, setError] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const logRef = useRef<HTMLPreElement>(null);
  const load = useCallback(() => {
    api.run(id).then(setRun).catch((e) => setError(message(e)));
  }, [id]);
  useEffect(load, [load]);
  // Keep polling for a moment after it finishes so the final log is picked up.
  const [settled, setSettled] = useState(0);
  useEffect(() => {
    if (!run || (!active(run) && settled > 1)) return;
    const timer = window.setTimeout(() => {
      if (!active(run)) setSettled((n) => n + 1);
      load();
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [run, settled, load]);
  useEffect(() => {
    const el = logRef.current;
    if (el && active(run)) el.scrollTop = el.scrollHeight;
  }, [run]);

  if (!run) {
    return <div className="page">{error ? <div className="banner error">{error}</div>
      : <p className="muted">Loading…</p>}</div>;
  }
  const tables = Object.entries(run.tables).sort(([a], [b]) => a.localeCompare(b));
  async function cancel() {
    setCancelling(true);
    setError("");
    try {
      setRun({ ...run!, ...(await api.cancelRun(id)) });
      setConfirmCancel(false);
      setSettled(0);
    } catch (e) {
      setError(message(e));
    } finally {
      setCancelling(false);
    }
  }
  return (
    <div className="page">
      <header className="page-head">
        <a href={ownerLink(run)} className="back">← {ownerName(run)}</a>
        <div className="row between wrap">
          <div className="row">
            <h1>Run #{run.id}</h1>
            <RunBadge status={run.status} />
            {run.fullReload && <span className="badge">Full reload</span>}
          </div>
          {active(run) && !confirmCancel && (
            <button className="danger" onClick={() => setConfirmCancel(true)}>Cancel run…</button>
          )}
        </div>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}
      {confirmCancel && active(run) && (
        <div className="banner warn row between wrap">
          <span>Stop this run? Tables it already finished keep their new rows; the next run
            carries on from there.</span>
          <span className="row">
            <button onClick={() => setConfirmCancel(false)}>Keep running</button>
            <button className="danger solid" disabled={cancelling} onClick={cancel}>
              {cancelling ? "Cancelling…" : "Cancel run"}</button>
          </span>
        </div>
      )}
      {run.error && (run.status === "failed"
        ? <div className="banner error" role="alert"><strong>What went wrong:</strong>{" "}
            {run.error}</div>
        : <div className="banner warn" role="status">{run.error}</div>)}
      <div className="grid">
        <section className="card">
          <h3>Tables</h3>
          {tables.length ? (
            <table className="table compact">
              <thead><tr><th>Destination table</th><th className="num">Rows loaded</th></tr></thead>
              <tbody>
                {tables.map(([t, n]) => (
                  <tr key={t}><td><code>{t}</code></td><td className="num">{rows(n)}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <p className="muted small">{active(run) ? "Counts appear when the run finishes."
              : "No tables were loaded."}</p>}
        </section>
        <section className="card">
          <h3>Details</h3>
          <dl className="facts">
            <dt>Queued</dt><dd>{new Date(run.createdAt).toLocaleString()}</dd>
            <dt>Started</dt><dd>{run.startedAt ? new Date(run.startedAt).toLocaleString() : "—"}</dd>
            <dt>Duration</dt><dd>{duration(run)}</dd>
            <dt>Rows loaded</dt><dd>{rows(run.rowsLoaded)}</dd>
            <dt>Trigger</dt><dd>{TRIGGER[run.trigger] ?? run.trigger}</dd>
          </dl>
        </section>
      </div>
      <section className="card">
        <div className="row between"><h3>Log</h3>
          <span className="muted small">Passwords are masked.</span></div>
        <pre className="log" ref={logRef}>{run.log || (active(run) ? "Waiting for output…"
          : "No output was recorded.")}</pre>
      </section>
    </div>
  );
}
