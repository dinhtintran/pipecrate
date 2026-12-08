import { ArrowClockwise, CopySimple, Pause, PencilSimple, Play, Plus } from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import { api, type ConnectionInfo, message, type RunInfo } from "../../api";
import {
  absolute, at, CHIP, type ChipStatus, go, isActive, StatusChip, TypeMark, usePolling, when,
} from "../../components";
import {
  count, FilterSelect, matches, SearchBox, SortHeader, StatusFilter, Toolbar, useSorted,
} from "../../listing";
import { RunHistory } from "../runs/RunPages";
import { Pager, usePaged } from "../../pager";

const MODE_LABEL = { full: "Replace", append: "Append", merge: "Upsert" } as const;

const STATUS_ORDER: ChipStatus[] = ["initial", "running", "succeeded", "skipped", "failed"];
const RANK: Record<string, number> = { failed: 0, running: 1, queued: 2, skipped: 3, cancelled: 4,
  succeeded: 5, initial: 6 };

/** The status a connection shows: its last run's, or "initial" before the first run. */
export const statusOf = (c: { lastRun: RunInfo | null }): ChipStatus =>
  c.lastRun ? (c.lastRun.status === "queued" ? "running" : c.lastRun.status) : "initial";

/** Chips for the statuses that matter, plus any other status that some row has. */
export function statusChips(counts: Record<string, number>): ChipStatus[] {
  return [...STATUS_ORDER, ...(Object.keys(counts) as ChipStatus[])
    .filter((s) => !STATUS_ORDER.includes(s))];
}

export function sortRank(status: ChipStatus): number {
  return RANK[status] ?? 9;
}

export function Frequency({ item }: { item: { schedule: { kind: string }; scheduleText: string;
                                              paused: boolean } }) {
  if (item.schedule.kind === "manual") return <span className="muted">Manual</span>;
  return <>{item.paused && <span className="tag">Paused</span>}{" "}{item.scheduleText}</>;
}

function ConnectorRef({ kind, connector, linked }: {
  kind: "sources" | "destinations"; connector: ConnectionInfo["source"]; linked: boolean;
}) {
  const content = <><TypeMark type={connector.type} />{connector.name}</>;
  return linked ? <a className="ref" href={`/${kind}/${connector.id}`}>{content}</a>
    : <span className="ref">{content}</span>;
}

export function ConnectionList({ canManageConnectors }: { canManageConnectors: boolean }) {
  const [rows, setRows] = useState<ConnectionInfo[] | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [destination, setDestination] = useState("");
  const load = useCallback(() => {
    api.connections().then(setRows).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);
  usePolling(load, !!rows?.some((c) => isActive(c.lastRun)), 3000);

  const base = (rows ?? []).filter((c) =>
    matches(query, c.name, c.source.name, c.destination.name, ...c.config.tables.map((t) => t.name))
    && (!source || String(c.source.id) === source)
    && (!destination || String(c.destination.id) === destination));
  const counts = count(base, statusOf);
  const visible = base.filter((c) => !status || statusOf(c) === status);
  const pick = useCallback((c: ConnectionInfo, key: string) =>
    key === "status" ? sortRank(statusOf(c)) : key === "last" ? c.lastRun?.createdAt ?? null
      : key === "next" ? (c.paused ? null : c.nextRunAt) : c.name.toLowerCase(), []);
  const { sorted, sort, setSort } = useSorted(visible, { key: "name", dir: 1 }, pick);
  const { items, pager } = usePaged(sorted, "connections",
                                    `${query}|${status}|${source}|${destination}|${sort.key}${sort.dir}`);
  const options = (pickRef: (c: ConnectionInfo) => { id: number; name: string }) =>
    [...new Map((rows ?? []).map((c) => [pickRef(c).id, pickRef(c).name])).entries()]
      .map(([id, name]) => ({ value: String(id), label: name }));
  const filtered = !!(query || status || source || destination);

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
    <div className="page list">
      <header className="page-head row between">
        <h1>Connections</h1>
        <button className="primary" onClick={() => go("/connections/new")}><Plus size={15} weight="bold" aria-hidden />Create connection</button>
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No connections yet</strong></p>
          <p>A connection copies tables from a source into a destination, on a schedule.</p>
          <button className="primary" onClick={() => go("/connections/new")}><Plus size={15} weight="bold" aria-hidden />Create connection</button>
        </section>
      ) : (
        <>
          <Toolbar active={filtered} onClear={() => { setQuery(""); setStatus(""); setSource("");
                                                      setDestination(""); }}>
            <SearchBox value={query} onChange={setQuery}
                       placeholder="Search by name, source, destination or table" />
            <FilterSelect label="Status" value={status} onChange={setStatus}
                          options={statusChips(counts).map((s) => ({ value: s, label: CHIP[s].label }))} />
            <FilterSelect label="Source" value={source} onChange={setSource}
                          options={options((c) => c.source)} />
            <FilterSelect label="Destination" value={destination} onChange={setDestination}
                          options={options((c) => c.destination)} />
          </Toolbar>
          <StatusFilter order={statusChips(counts)} counts={counts} value={status} onChange={setStatus} />
          <div className="list-table connections-table">
            <table className="table">
              <thead>
                <tr>
                  <SortHeader label="Name" field="name" sort={sort} onSort={setSort} />
                  <th>Source</th><th className="hide-sm">Destination</th>
                  <SortHeader label="Status" field="status" sort={sort} onSort={setSort} />
                  <th className="hide-sm">Sync frequency</th>
                  <SortHeader label="Last run" field="last" sort={sort} onSort={setSort} className="hide-sm" />
                  <SortHeader label="Next run" field="next" sort={sort} onSort={setSort} className="hide-sm" />
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <a className="name" href={`/connections/${c.id}`}>{c.name}</a>
                      <span className="tags">
                        <span className="tag">{c.config.tables.length} table{c.config.tables.length === 1 ? "" : "s"}</span>
                        {c.config.tablePrefix && <span className="tag mono">{c.config.tablePrefix}</span>}
                      </span>
                    </td>
                    <td><ConnectorRef kind="sources" connector={c.source} linked={canManageConnectors} /></td>
                    <td className="hide-sm"><ConnectorRef kind="destinations" connector={c.destination}
                                                        linked={canManageConnectors} /></td>
                    <td><StatusChip status={statusOf(c)} title={c.lastRun?.error ?? undefined} /></td>
                    <td className="hide-sm freq"><Frequency item={c} /></td>
                    <td className="hide-sm" title={absolute(c.lastRun?.createdAt ?? null)}>
                      {c.lastRun ? when(c.lastRun.createdAt) : <span className="muted">Never</span>}</td>
                    <td className="hide-sm" title={c.paused ? undefined : absolute(c.nextRunAt)}>
                      {c.paused ? <span className="muted">Paused</span> : c.nextRunAt ? when(c.nextRunAt)
                        : <span className="muted">—</span>}</td>
                    <td className="actions-cell">
                      <button className="small-btn btn-icon" disabled={isActive(c.lastRun)} onClick={() => run(c.id)}
                              title="Run now" aria-label="Run now">
                        <Play size={13} weight="fill" aria-hidden />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {sorted.length === 0 && <p className="list-empty">No connections match these filters.</p>}
            <Pager {...pager} noun="connections" />
          </div>
          <p className="list-foot">{sorted.length} of {rows.length} connection{rows.length === 1 ? "" : "s"}</p>
        </>
      )}
    </div>
  );
}

export function ConnectionDetail({ id, canManageConnectors }: {
  id: number; canManageConnectors: boolean;
}) {
  const [connection, setConnection] = useState<ConnectionInfo | null>(null);
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<"" | "reload" | "delete" | "cancel">("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([api.connection(id), api.runs(id, 1)])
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
        <a href="/connections" className="back">← Connections</a>
        <div className="row between wrap">
          <div className="stack-sm">
            <h1>{connection.name}</h1>
            <div className="row wrap muted">
              <ConnectorRef kind="sources" connector={connection.source} linked={canManageConnectors} />
              <span aria-hidden>→</span>
              <ConnectorRef kind="destinations" connector={connection.destination}
                            linked={canManageConnectors} />
              <span>· {connection.destination.type === "s3" ? "folder"
                : connection.destination.type === "bigquery" ? "dataset" : "schema"}{" "}
                <code>{connection.destination.schema}</code></span>
            </div>
          </div>
          <div className="row wrap">
            <button onClick={() => go(`/connections/${id}/edit`)} disabled={active}><PencilSimple size={15} aria-hidden />Edit</button>
            <button onClick={() => go(`/connections/${id}/duplicate`)}>
              <CopySimple size={15} aria-hidden />Duplicate</button>
            {active ? (
              <button className="danger" disabled={busy} onClick={() => setConfirm("cancel")}>
                Cancel run…</button>
            ) : (
              <button onClick={() => setConfirm("reload")} disabled={busy}><ArrowClockwise size={15} aria-hidden />Full reload…</button>
            )}
            <button className="primary" disabled={active || busy}
                    onClick={() => act(() => api.startRun(id))}>
              {active ? "Running…" : <><Play size={13} weight="fill" aria-hidden />Run now</>}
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
            <button disabled={busy} onClick={() => act(() => api.resume(id))}><Play size={13} weight="fill" aria-hidden />Resume</button>
          ) : (
            <button disabled={busy} onClick={() => act(() => api.pause(id))}><Pause size={14} weight="fill" aria-hidden />Pause</button>
          ))}
          <button onClick={() => go(`/connections/${id}/edit`)} disabled={active}>
            Change schedule</button>
        </div>
      </section>

      <div className="grid">
        <section className="card flush">
          <div className="table-tools"><h3>Runs</h3></div>
          <RunHistory connection={id} version={`${runs?.[0]?.id}:${runs?.[0]?.status}`}
                      empty={<p className="muted pad">No runs yet. Press <strong>Run now</strong> to
                        copy the data.</p>} />
        </section>
        <section className="card">
          <h3>Tables ({config.tables.length})</h3>
          <ul className="plain-list">
            {config.tables.map((t) => (
              <li key={t.name}>
                <code>{t.name}</code> → <code>{config.tablePrefix}{t.name}</code>
                <span className="muted small block">
                  {connection.source.type === "s3" || connection.source.type === "gcs"
                    || connection.source.type === "adls"
                    ? t.mode === "append" ? "Append new or changed files" : MODE_LABEL[t.mode]
                    : MODE_LABEL[t.mode]}{t.cursor ? ` by ${t.cursor}` : ""}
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
                        go("/connections");
                      })}>Delete permanently</button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
