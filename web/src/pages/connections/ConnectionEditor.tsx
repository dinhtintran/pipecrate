import { type FormEvent, useEffect, useMemo, useState } from "react";
import {
  api, ApiError, type ConnectorOption, type DiscoveredTable, type Discovery, message,
  type Schedule, type SyncMode, type TableSync,
} from "../../api";
import { go, TypeMark } from "../../components";
import { ScheduleField } from "./ScheduleField";

const MODES: { id: SyncMode; label: string; help: string }[] = [
  { id: "full", label: "Replace", help: "Copy the whole table every run." },
  { id: "append", label: "Append new rows", help: "Add rows with a newer cursor value." },
  { id: "merge", label: "Upsert changes", help: "New and changed rows replace old ones." },
];

type Pick = { selected: boolean; mode: SyncMode; cursor: string | null };

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 24);
}

function defaults(t: DiscoveredTable): Pick {
  return { selected: false, mode: t.suggestedMode, cursor: t.suggestedCursor };
}

export function ConnectionEditor({ id, canManageConnectors }: {
  id?: number; canManageConnectors: boolean;
}) {
  const [sources, setSources] = useState<ConnectorOption[] | null>(null);
  const [destinations, setDestinations] = useState<ConnectorOption[] | null>(null);
  const [name, setName] = useState("");
  const [sourceId, setSourceId] = useState<number | null>(null);
  const [destinationId, setDestinationId] = useState<number | null>(null);
  const [schema, setSchema] = useState<string | undefined>(undefined);
  const [prefix, setPrefix] = useState("");
  const [prefixTouched, setPrefixTouched] = useState(false);
  const [discovery, setDiscovery] = useState<Discovery | null>(null);
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [saved, setSaved] = useState<TableSync[] | null>(null);
  const [schedule, setSchedule] = useState<Schedule | null>(id ? null : { kind: "manual" });
  const [filter, setFilter] = useState("");
  const [loadingTables, setLoadingTables] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    Promise.all([api.connectionOptions(), id ? api.connection(id) : Promise.resolve(null)])
      .then(([{ sources: s, destinations: d }, c]) => {
        setSources(s);
        setDestinations(d);
        if (c) {
          setName(c.name);
          setSourceId(c.source.id);
          setDestinationId(c.destination.id);
          setSchema(c.config.schema);
          setPrefix(c.config.tablePrefix);
          setPrefixTouched(true);
          setSaved(c.config.tables);
          setSchedule(c.schedule);
        } else {
          if (s.length === 1) setSourceId(s[0].id);
          if (d.length === 1) setDestinationId(d[0].id);
        }
      })
      .catch((e) => setError(message(e)));
  }, [id]);

  // Discover tables whenever the source or schema changes.
  useEffect(() => {
    if (!sourceId) return;
    let current = true;
    setDiscovery(null);
    setPicks({});
    setLoadingTables(true);
    setError("");
    api.discover(sourceId, schema)
      .then((found) => {
        if (!current) return;
        setDiscovery(found);
        const next: Record<string, Pick> = {};
        for (const t of found.tables) next[t.name] = defaults(t);
        for (const t of saved ?? []) {
          if (next[t.name]) next[t.name] = { selected: true, mode: t.mode, cursor: t.cursor };
        }
        setPicks(next);
      })
      .catch((e) => { if (current) setError(message(e)); })
      .finally(() => { if (current) setLoadingTables(false); });
    return () => { current = false; };
  }, [sourceId, schema]);

  const source = sources?.find((s) => s.id === sourceId);
  const destination = destinations?.find((d) => d.id === destinationId);
  useEffect(() => {
    if (!source || prefixTouched) return;
    setPrefix(`${slug(source.name)}_`);
    if (!name && destination) setName(`${source.name} to ${destination.name}`.slice(0, 64));
  }, [source, destination]);

  const tables = useMemo(() => (discovery?.tables ?? [])
    .filter((t) => t.name.toLowerCase().includes(filter.toLowerCase())), [discovery, filter]);
  const chosen = Object.entries(picks).filter(([, p]) => p.selected);
  const missingCursor = chosen.filter(([, p]) => p.mode !== "full" && !p.cursor).map(([n]) => n);
  const allVisibleSelected = tables.length > 0 && tables.every((t) => picks[t.name]?.selected);

  function update(table: string, patch: Partial<Pick>) {
    setPicks((all) => ({ ...all, [table]: { ...all[table], ...patch } }));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!sourceId || !destinationId || !discovery) return;
    setBusy(true);
    setError("");
    setFieldErrors({});
    const body = {
      name, sourceId, destinationId, schedule: schedule ?? { kind: "manual" as const },
      config: {
        schema: discovery.schema, tablePrefix: prefix,
        tables: chosen.map(([table, p]) => ({ name: table, mode: p.mode,
                                              cursor: p.mode === "full" ? null : p.cursor })),
      },
    };
    try {
      const result = id ? await api.updateConnection(id, body) : await api.createConnection(body);
      go(`#/connections/${result.id}`);
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError) setFieldErrors(e.fields);
    } finally {
      setBusy(false);
    }
  }

  if (sources && destinations && (!sources.length || !destinations.length)) {
    return (
      <div className="page narrow">
        <a href="#/connections" className="back">← Connections</a>
        <h1>New connection</h1>
        <section className="card empty-state">
          <p>A connection needs a source and a destination first.</p>
          {canManageConnectors ? (
            <div className="row wrap">
              {!sources.length && <button className="primary" onClick={() => go("#/sources/new")}>
                Add a source</button>}
              {!destinations.length && <button onClick={() => go("#/destinations/new")}>
                Add a destination</button>}
            </div>
          ) : <p>Ask an admin to set up the missing connector.</p>}
        </section>
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <a href={id ? `#/connections/${id}` : "#/connections"} className="back">
          ← {id ? "Connection" : "Connections"}</a>
        <h1>{id ? "Edit connection" : "New connection"}</h1>
        <p className="muted">Choose where data comes from, where it goes, and which tables to copy.</p>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}
      <form className="settings-layout connection-form" onSubmit={save} noValidate>
        <section className="card form connection-endpoints">
          <h3>Source and destination</h3>
          <div className="fields">
            <label>
              <span>Source</span>
              <span className="row connector-select">
                {source && <TypeMark type={source.type} />}
                <select value={sourceId ?? ""} onChange={(e) => {
                  setSourceId(Number(e.target.value) || null);
                  setSchema(undefined);
                  setSaved(null);
                }}>
                  <option value="" disabled>Choose a source</option>
                  {sources?.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.typeTitle})</option>)}
                </select>
              </span>
              {fieldErrors.sourceId && <span className="field-error">{fieldErrors.sourceId}</span>}
            </label>
            <label>
              <span>Destination</span>
              <span className="row connector-select">
                {destination && <TypeMark type={destination.type} />}
                <select value={destinationId ?? ""}
                        onChange={(e) => setDestinationId(Number(e.target.value) || null)}>
                  <option value="" disabled>Choose a destination</option>
                  {destinations?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              </span>
              {fieldErrors.destinationId && <span className="field-error">{fieldErrors.destinationId}</span>}
            </label>
            <label>
              <span>Name</span>
              <input value={name} maxLength={64} required placeholder="Shop to warehouse"
                     onChange={(e) => setName(e.target.value)} />
              {fieldErrors.name && <span className="field-error">{fieldErrors.name}</span>}
            </label>
            <label>
              <span>Table name prefix</span>
              <input value={prefix} maxLength={32} placeholder="shop_"
                     onChange={(e) => { setPrefix(e.target.value); setPrefixTouched(true); }} />
              <span className="muted small">
                {destination ? <>Tables land in schema <code>{destination.schema}</code> as{" "}
                  <code>{prefix}orders</code>.</> : "Keeps tables from different sources apart."}
              </span>
              {fieldErrors.tablePrefix && <span className="field-error">{fieldErrors.tablePrefix}</span>}
            </label>
          </div>
        </section>

        <section className="card flush connection-tables">
          <div className="table-tools">
            <h3>Tables</h3>
            {discovery && discovery.schemas.length > 1 && (
              <select aria-label="Schema" value={discovery.schema} className="auto"
                      onChange={(e) => { setSchema(e.target.value); setSaved(null); }}>
                {discovery.schemas.map((s) => <option key={s}>{s}</option>)}
              </select>
            )}
            <input className="auto" placeholder="Filter tables" value={filter}
                   onChange={(e) => setFilter(e.target.value)} aria-label="Filter tables" />
            <span className="muted small grow-right">{chosen.length} selected</span>
          </div>
          {!sourceId ? <p className="muted pad">Choose a source to see its tables.</p>
            : loadingTables ? <p className="muted pad">Reading tables…</p>
            : !discovery ? null
            : discovery.tables.length === 0 ? <p className="muted pad">No tables in this schema.</p> : (
              <table className="table sync-table">
                <thead>
                  <tr>
                    <th className="check-col">
                      <input type="checkbox" checked={allVisibleSelected} aria-label="Select all"
                             onChange={(e) => tables.forEach((t) =>
                               update(t.name, { selected: e.target.checked }))} />
                    </th>
                    <th>Table</th><th>How to sync</th><th>Cursor column</th>
                  </tr>
                </thead>
                <tbody>
                  {tables.map((t) => {
                    const p = picks[t.name];
                    if (!p) return null;
                    return (
                      <tr key={t.name} className={p.selected ? "" : "dim"}>
                        <td className="check-col">
                          <input type="checkbox" checked={p.selected} aria-label={`Sync ${t.name}`}
                                 onChange={(e) => update(t.name, { selected: e.target.checked })} />
                        </td>
                        <td>
                          <strong>{t.name}</strong>
                          <span className="muted small block">
                            {t.columns.length} columns
                            {t.primaryKey.length ? ` · key ${t.primaryKey.join(", ")}` : " · no primary key"}
                          </span>
                        </td>
                        <td>
                          <select value={p.mode} disabled={!p.selected || t.supportedModes?.length === 1}
                                  aria-label={`Mode for ${t.name}`}
                                  onChange={(e) => update(t.name, { mode: e.target.value as SyncMode,
                                    cursor: p.cursor ?? t.suggestedCursor })}>
                            {MODES.filter((m) => !t.supportedModes || t.supportedModes.includes(m.id)).map((m) => (
                              <option key={m.id} value={m.id} disabled={m.id === "merge" && !t.primaryKey.length}>
                                {m.label}{m.id === "merge" && !t.primaryKey.length ? " (needs a key)" : ""}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          {p.mode === "full" ? <span className="muted small">Not needed</span> : (
                            <select value={p.cursor ?? ""} disabled={!p.selected}
                                    aria-label={`Cursor for ${t.name}`}
                                    onChange={(e) => update(t.name, { cursor: e.target.value || null })}>
                              <option value="">Choose a column</option>
                              {t.columns.map((c) => <option key={c.name} value={c.name}>
                                {c.name} ({c.type.toLowerCase()})</option>)}
                            </select>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          {fieldErrors.tables && <p className="field-error pad">{fieldErrors.tables}</p>}
        </section>

        <aside className="stack connection-sidebar" aria-label="Schedule and sync guide">
          {schedule && (
            <section className="card form">
              <ScheduleField value={schedule} onChange={setSchedule} error={fieldErrors.schedule} />
            </section>
          )}
          <section className="card settings-guide">
            <h3>Sync modes</h3>
            <dl>
              {MODES.map((mode) => (
                <div key={mode.id}>
                  <dt className="small">{mode.label}</dt>
                  <dd className="muted small">{mode.help}</dd>
                </div>
              ))}
            </dl>
            <p className="muted small">
              Append and upsert need a cursor such as <code>updated_at</code>. Upsert also needs a primary key.
            </p>
          </section>
        </aside>

        <div className="row between wrap connection-actions">
          <span className="small error-text">
            {missingCursor.length > 0 && `Choose a cursor column for: ${missingCursor.join(", ")}`}
          </span>
          <button className="primary" disabled={busy || !name.trim() || !chosen.length
                                                 || missingCursor.length > 0 || !destinationId}>
            {busy ? "Saving…" : id ? "Save changes" : "Create connection"}
          </button>
        </div>
      </form>
    </div>
  );
}
