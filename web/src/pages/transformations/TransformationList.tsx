import { Play, Plus } from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import { api, message, type TransformationInfo, type TransformMode } from "../../api";
import {
  absolute, CHIP, go, isActive, StatusChip, TypeMark, usePolling, when,
} from "../../components";
import {
  count, FilterSelect, matches, SearchBox, SortHeader, StatusFilter, Toolbar, useSorted,
} from "../../listing";
import { Frequency, sortRank, statusChips, statusOf } from "../connections/ConnectionPages";
import { Pager, usePaged } from "../../pager";

export const MODE_LABEL: Record<TransformMode, string> = {
  overwrite: "Replace the table", append: "Add to the table", merge: "Update by key",
};

export function TransformationList() {
  const [rows, setRows] = useState<TransformationInfo[] | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [mode, setMode] = useState("");
  const load = useCallback(() => {
    api.transformations().then(setRows).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);
  usePolling(load, !!rows?.some((t) => isActive(t.lastRun)), 3000);

  const base = (rows ?? []).filter((t) => matches(query, t.name, t.target, t.afterConnection?.name)
    && (!mode || t.mode === mode));
  const counts = count(base, statusOf);
  const visible = base.filter((t) => !status || statusOf(t) === status);
  const pick = useCallback((t: TransformationInfo, key: string) =>
    key === "status" ? sortRank(statusOf(t)) : key === "last" ? t.lastRun?.createdAt ?? null
      : key === "next" ? (t.paused ? null : t.nextRunAt) : t.name.toLowerCase(), []);
  const { sorted, sort, setSort } = useSorted(visible, { key: "name", dir: 1 }, pick);
  const { items, pager } = usePaged(sorted, "transformations",
                                    `${query}|${status}|${mode}|${sort.key}${sort.dir}`);

  async function run(id: number) {
    setError("");
    try {
      await api.startTransformation(id);
      load();
    } catch (e) {
      setError(message(e));
    }
  }

  const create = (
    <button className="primary" onClick={() => go("/transformations/new")}>
      <Plus size={15} weight="bold" aria-hidden />Create transformation</button>
  );
  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>Transformations</h1>
        {create}
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No transformations yet</strong></p>
          <p>Write a SELECT over your loaded tables and choose where to save the result.</p>
          {create}
        </section>
      ) : (
        <>
          <Toolbar active={!!(query || status || mode)}
                   onClear={() => { setQuery(""); setStatus(""); setMode(""); }}>
            <SearchBox value={query} onChange={setQuery}
                       placeholder="Search by name, table or connection" />
            <FilterSelect label="Status" value={status} onChange={setStatus}
                          options={statusChips(counts).map((s) => ({ value: s, label: CHIP[s].label }))} />
            <FilterSelect label="How it writes" value={mode} onChange={setMode}
                          options={Object.entries(MODE_LABEL).map(([value, label]) => ({ value, label }))} />
          </Toolbar>
          <StatusFilter order={statusChips(counts)} counts={counts} value={status} onChange={setStatus} />
          <div className="list-table">
            <table className="table">
              <thead>
                <tr>
                  <SortHeader label="Name" field="name" sort={sort} onSort={setSort} />
                  <th>Writes</th><th className="hide-sm">Runs after</th>
                  <SortHeader label="Status" field="status" sort={sort} onSort={setSort} />
                  <th className="hide-sm">Sync frequency</th>
                  <SortHeader label="Last run" field="last" sort={sort} onSort={setSort} className="hide-sm" />
                  <SortHeader label="Next run" field="next" sort={sort} onSort={setSort} className="hide-sm" />
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((t) => (
                  <tr key={t.id}>
                    <td>
                      <a className="name" href={`/transformations/${t.id}`}>{t.name}</a>
                      <span className="tags"><span className="tag">{MODE_LABEL[t.mode]}</span>
                        {t.mode === "merge" && <span className="tag mono">key {t.keys.join(", ")}</span>}</span>
                    </td>
                    <td><a className="ref" href={`/transformations/${t.id}`}>
                      <TypeMark type="lakehouse" /><span className="mono">{t.target}</span></a></td>
                    <td className="hide-sm">
                      {t.afterConnection ? <a className="ref" href={`/connections/${t.afterConnection.id}`}>
                        {t.afterConnection.name}</a> : <span className="muted">—</span>}
                    </td>
                    <td><StatusChip status={statusOf(t)} title={t.lastRun?.error ?? undefined} /></td>
                    <td className="hide-sm freq">
                      {t.schedule.kind === "manual" && t.afterConnection
                        ? <span className="muted">After its connection</span> : <Frequency item={t} />}
                    </td>
                    <td className="hide-sm" title={absolute(t.lastRun?.createdAt ?? null)}>
                      {t.lastRun ? when(t.lastRun.createdAt) : <span className="muted">Never</span>}</td>
                    <td className="hide-sm" title={t.paused ? undefined : absolute(t.nextRunAt)}>
                      {t.paused ? <span className="muted">Paused</span> : t.nextRunAt ? when(t.nextRunAt)
                        : <span className="muted">—</span>}</td>
                    <td className="actions-cell">
                      <button className="small-btn btn-icon" disabled={isActive(t.lastRun)} onClick={() => run(t.id)}
                              title="Run now" aria-label="Run now">
                        <Play size={13} weight="fill" aria-hidden />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {sorted.length === 0 && <p className="list-empty">No transformations match these filters.</p>}
            <Pager {...pager} noun="transformations" />
          </div>
          <p className="list-foot">{sorted.length} of {rows.length} transformation{rows.length === 1 ? "" : "s"}</p>
        </>
      )}
    </div>
  );
}
