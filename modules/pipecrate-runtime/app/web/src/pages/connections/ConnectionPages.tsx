import { useCallback, useEffect, useState } from "react";
import { api, type ConnectionInfo, message, type RunInfo } from "../../api";
import { at, go, isActive, RunBadge, TypeMark, when } from "../../components";
import { RunsTable } from "../runs/RunPages";

const MODE_LABEL = { full: "Replace", append: "Append", merge: "Upsert" } as const;

/** "Every hour · next Thu 26 Nov, 06:00", "Paused", or "Manual". */
function ScheduleSummary({ c }: { c: ConnectionInfo }) {
  if (c.schedule.kind === "manual") return <span className="muted small">Manual</span>;
  return (
    <>
      <span className="small">{c.scheduleText}</span>
      {c.paused ? <span className="badge small-badge">Paused</span>
        : c.nextRunAt && <span className="muted small block">next {at(c.nextRunAt, c.timezone)}</span>}
    </>
  );
}

/** Poll `load` every `ms` while `active` is true. */
function usePolling(load: () => void, active: boolean, ms: number) {
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, ms);
    return () => window.clearInterval(timer);
  }, [load, active, ms]);
}

export function ConnectionList() {
  const [rows, setRows] = useState<ConnectionInfo[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api.connections().then(setRows).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);
  usePolling(load, !!rows?.some((c) => isActive(c.lastRun)), 3000);

  async function run(id: number) {
    setError("");
    try {
      await api.startRun(id);
      load();
    } catch (e) {
      setError(message(e));
    }
  }

  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1>Connections</h1>
          <p className="muted">Each connection copies tables from a source into a destination.</p>
        </div>
        <button className="primary" onClick={() => go("#/connections/new")}>New connection</button>
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No connections yet</strong></p>
          <p>Pick a source, a destination and the tables to copy.</p>
          <button className="primary" onClick={() => go("#/connections/new")}>New connection</button>
        </section>
      ) : (
        <section className="card flush">
          <table className="table">
            <thead>
              <tr><th>Name</th><th className="hide-sm">Schedule</th><th>Last run</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id}>
                  <td>
                    <a className="name-cell" href={`#/connections/${c.id}`}>
                      <TypeMark type={c.source.type} />
                      <span>
                        <strong>{c.name}</strong>
                        <span className="muted small block">{c.source.name} → {c.destination.name}</span>
                      </span>
                    </a>
                  </td>
                  <td className="hide-sm"><ScheduleSummary c={c} /></td>
                  <td>
                    {c.lastRun ? <>
                      <RunBadge status={c.lastRun.status} />
                      <span className="muted small block">{when(c.lastRun.createdAt)}</span>
                    </> : <span className="muted small">Never run</span>}
                  </td>
                  <td className="actions-cell">
                    <button className="small-btn" disabled={isActive(c.lastRun)}
                            onClick={() => run(c.id)}>
                      {isActive(c.lastRun) ? "Running…" : "Run now"}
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

export function ConnectionDetail({ id }: { id: number }) {
  const [connection, setConnection] = useState<ConnectionInfo | null>(null);
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<"" | "reload" | "delete" | "cancel">("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([api.connection(id), api.runs(id, 25)])
      .then(([c, r]) => { setConnection(c); setRuns(r); })
      .catch((e) => setError(message(e)));
  }, [id]);
  useEffect(load, [load]);
  const active = isActive(runs?.[0]);
  usePolling(load, active, 2000);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await work();
      setConfirm("");
      load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  if (!connection) {
    return <div className="page">{error ? <div className="banner error">{error}</div>
      : <p className="muted">Loading…</p>}</div>;
  }
  const { config } = connection;
  return (
    <div className="page">
      <header className="page-head">
        <a href="#/connections" className="back">← Connections</a>
        <div className="row between wrap">
          <div className="row">
            <TypeMark type={connection.source.type} />
            <div>
              <h1>{connection.name}</h1>
              <p className="muted">
                <a href={`#/sources/${connection.source.id}`}>{connection.source.name}</a> →{" "}
                <a href={`#/destinations/${connection.destination.id}`}>{connection.destination.name}</a>
                {" "}· schema <code>{connection.destination.schema}</code>
              </p>
            </div>
          </div>
          <div className="row wrap">
            <button onClick={() => go(`#/connections/${id}/edit`)} disabled={active}>Edit</button>
            {active ? (
              <button className="danger" disabled={busy} onClick={() => setConfirm("cancel")}>
                Cancel run…</button>
            ) : (
              <button onClick={() => setConfirm("reload")} disabled={busy}>Full reload…</button>
            )}
            <button className="primary" disabled={active || busy}
                    onClick={() => act(() => api.startRun(id))}>
              {active ? "Running…" : "Run now"}
            </button>
          </div>
        </div>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}
      {confirm === "reload" && (
        <div className="banner warn row between wrap">
          <span>Full reload drops this connection's tables in the destination and copies every
            row again. Use it after changing how tables sync.</span>
          <span className="row">
            <button onClick={() => setConfirm("")}>Cancel</button>
            <button className="primary" disabled={busy}
                    onClick={() => act(() => api.startRun(id, true))}>Reload everything</button>
          </span>
        </div>
      )}

      {confirm === "cancel" && runs?.[0] && (
        <div className="banner warn row between wrap">
          <span>Stop run #{runs[0].id}? Tables it already finished keep their new rows; the next
            run carries on from there.</span>
          <span className="row">
            <button onClick={() => setConfirm("")}>Keep running</button>
            <button className="danger solid" disabled={busy}
                    onClick={() => act(() => api.cancelRun(runs[0].id))}>Cancel run</button>
          </span>
        </div>
      )}

      <section className="card row between wrap">
        <div>
          <h3>Schedule</h3>
          <p className="muted small">
            {connection.schedule.kind === "manual" ? "Runs only when you press Run now."
              : connection.paused ? <>{connection.scheduleText}. <strong>Paused</strong>: scheduled
                runs are off until you resume. Run now still works.</>
              : <>{connection.scheduleText} ({connection.timezone}).
                {connection.nextRunAt && <> Next run {at(connection.nextRunAt, connection.timezone)}.</>}</>}
          </p>
        </div>
        <div className="row">
          {connection.schedule.kind !== "manual" && (connection.paused ? (
            <button disabled={busy} onClick={() => act(() => api.resume(id))}>Resume</button>
          ) : (
            <button disabled={busy} onClick={() => act(() => api.pause(id))}>Pause</button>
          ))}
          <button onClick={() => go(`#/connections/${id}/edit`)} disabled={active}>
            Change schedule</button>
        </div>
      </section>

      <div className="grid">
        <section className="card flush">
          <div className="table-tools"><h3>Runs</h3></div>
          {runs && runs.length ? <RunsTable runs={runs} />
            : <p className="muted pad">No runs yet. Press <strong>Run now</strong> to copy the data.</p>}
        </section>
        <section className="card">
          <h3>Tables ({config.tables.length})</h3>
          <ul className="plain-list">
            {config.tables.map((t) => (
              <li key={t.name}>
                <code>{t.name}</code> → <code>{config.tablePrefix}{t.name}</code>
                <span className="muted small block">
                  {MODE_LABEL[t.mode]}{t.cursor ? ` by ${t.cursor}` : ""}
                </span>
              </li>
            ))}
          </ul>
          <p className="muted small">Source schema <code>{config.schema}</code>.</p>
        </section>
      </div>

      <section className="card danger-zone">
        <div className="row between">
          <div>
            <h3>Delete connection</h3>
            <p className="muted small">Removes the connection and its run history. Loaded tables
              stay in the destination.</p>
          </div>
          {confirm !== "delete" ? (
            <button className="danger" disabled={active} onClick={() => setConfirm("delete")}>
              Delete…</button>
          ) : (
            <div className="row">
              <button onClick={() => setConfirm("")}>Cancel</button>
              <button className="danger solid" disabled={busy}
                      onClick={() => act(async () => {
                        await api.deleteConnection(id);
                        go("#/connections");
                      })}>Delete permanently</button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
