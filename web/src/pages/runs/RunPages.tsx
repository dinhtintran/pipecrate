import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, message, type RunInfo, type RunPage, type RunQuery } from "../../api";
import {
  absolute, type ChipStatus, duration, go, isActive as active, RunBadge, rows, StatusChip, usePolling,
  when,
} from "../../components";
import { FilterSelect, SearchBox, StatusFilter, Toolbar } from "../../listing";
import { Pager, usePageSize } from "../../pager";

function ownerName(run: RunInfo): string | null {
  return run.kind === "transformation" ? run.transformationName : run.connectionName;
}

function ownerLink(run: RunInfo): string {
  return run.kind === "transformation"
    ? `/transformations/${run.transformationId}`
    : `/connections/${run.connectionId}`;
}

const TRIGGER: Record<string, string> = {
  manual: "Run now", schedule: "Schedule", connection: "After its connection",
};

const TRIGGER_SHORT: Record<string, string> = {
  manual: "Run now", schedule: "Scheduled", connection: "After connection",
};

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
          <tr key={r.id} className="clickable" onClick={() => go(`/runs/${r.id}`)}>
            <td>
              <a className="name" href={`/runs/${r.id}`}>#{r.id}</a>
              {r.fullReload && <span className="tag small-badge">Full reload</span>}
              <span className="cell-sub">{TRIGGER_SHORT[r.trigger] ?? r.trigger}</span>
            </td>
            {showConnection && (
              <td>
                <a className="ref" href={ownerLink(r)} onClick={(e) => e.stopPropagation()}>{ownerName(r)}</a>
                <span className="cell-sub">{r.kind === "transformation" ? "Transformation" : "Connection"}</span>
              </td>
            )}
            <td>
              <StatusChip status={r.status} />
              {r.error && r.status !== "succeeded" && (
                <span className={`cell-sub clamp ${r.status === "failed" ? "error-text" : ""}`}
                      title={r.error}>{r.error}</span>
              )}
            </td>
            <td className="hide-sm" title={absolute(r.startedAt ?? r.createdAt)}>{when(r.startedAt ?? r.createdAt)}</td>
            <td className="hide-sm">{duration(r)}</td>
            <td className="num">{rows(r.rowsLoaded)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const RUN_ORDER: ChipStatus[] = ["running", "succeeded", "skipped", "failed", "cancelled"];

/** One page of the run history from the server; polls while a run on the page is active. */
function useRunPage(filters: RunQuery, key: string, initialSize = 25) {
  const [size, setSize] = usePageSize(key, initialSize);
  const [page, setPage] = useState(0);
  const [data, setData] = useState<RunPage | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const latest = useRef(0);
  const filterKey = JSON.stringify(filters);
  useEffect(() => setPage(0), [filterKey, size]);
  const load = useCallback(() => {
    const ticket = ++latest.current;
    setBusy(true);
    api.runPage({ ...JSON.parse(filterKey), offset: page * size, limit: size })
      .then((result: RunPage) => {
        if (ticket !== latest.current) return; // an answer for an older page or filter
        setData(result);
        setError("");
        // Runs were deleted (or the filter shrank) under a later page: go to the last one.
        if (!result.runs.length && page > 0 && result.total) {
          setPage(Math.floor((result.total - 1) / size));
        }
      })
      .catch((e) => { if (ticket === latest.current) setError(message(e)); })
      .finally(() => { if (ticket === latest.current) setBusy(false); });
  }, [filterKey, page, size]);
  useEffect(load, [load]);
  usePolling(load, !!data?.runs.some((r) => active(r)), 3000);
  return { data, error, busy, reload: load,
           pager: { page, size, total: data?.total ?? 0, onPage: setPage, onSize: setSize,
                    busy } };
}

/** Text that settles: changes only after the person stops typing for a moment. */
function useSettled(value: string, ms = 300) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

export function RunList() {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [trigger, setTrigger] = useState("");
  const [status, setStatus] = useState("");
  const q = useSettled(query.trim());
  const { data, error, pager } = useRunPage({ q, kind, trigger, status }, "runs");
  const filtered = !!(q || kind || trigger || status);
  const counts: Partial<Record<ChipStatus, number>> = data?.statusCounts ?? {};

  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>Runs</h1>
      </header>
      {error && <div className="banner error">{error}</div>}
      {data === null ? (!error && <p className="muted">Loading…</p>) : !filtered && data.total === 0 ? (
        <section className="card empty-state">
          <p><strong>No runs yet</strong></p>
          <p>Open a connection and press <strong>Run now</strong>.</p>
        </section>
      ) : (
        <>
          <Toolbar active={!!(query || kind || trigger || status)}
                   onClear={() => { setQuery(""); setKind(""); setTrigger(""); setStatus(""); }}>
            <SearchBox value={query} onChange={setQuery} placeholder="Search by name, run number or error" />
            <FilterSelect label="Type" value={kind} onChange={setKind} options={[
              { value: "connection", label: "Connections" },
              { value: "transformation", label: "Transformations" }]} />
            <FilterSelect label="Started by" value={trigger} onChange={setTrigger}
                          options={Object.entries(TRIGGER_SHORT).map(([value, label]) => ({ value, label }))} />
          </Toolbar>
          <StatusFilter order={RUN_ORDER} counts={counts} value={status} onChange={setStatus} />
          <div className="list-table">
            <RunsTable runs={data.runs} showConnection />
            {data.runs.length === 0 && <p className="list-empty">No runs match these filters.</p>}
            <Pager {...pager} noun="runs" />
          </div>
        </>
      )}
    </div>
  );
}

/** The runs of one connection or transformation, a page at a time. `version` changes when
 * the page above knows of a new or finished run, so the history loads again. */
export function RunHistory({ connection, transformation, version, empty }: {
  connection?: number;
  transformation?: number;
  version: string;
  empty: ReactNode;
}) {
  const { data, error, pager, reload } = useRunPage({ connection, transformation },
                                                     "run-history", 10);
  useEffect(() => { reload(); }, [version]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error-text pad">{error}</p>;
  if (!data) return <p className="muted pad">Loading…</p>;
  if (!data.total) return <>{empty}</>;
  return <><RunsTable runs={data.runs} /><Pager {...pager} noun="runs" /></>;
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
              <thead><tr><th>Table</th><th className="num">Rows written</th></tr></thead>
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
            <dt>Rows written</dt><dd>{rows(run.rowsLoaded)}</dd>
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
