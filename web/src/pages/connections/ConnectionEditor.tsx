import { type FormEvent, useEffect, useMemo, useState } from "react";
import {
  api, ApiError, type ConnectorOption, type DiscoveredTable, type Discovery, message,
  type Schedule, type SyncMode, type TableSync,
} from "../../api";
import { go, TypeMark } from "../../components";
import { GuideButton } from "../../docs/GuideButton";
import { type ReportPick, ReportTables } from "./ReportTables";
import { type Pick, SheetTables } from "./SheetTables";
import { ScheduleField } from "./ScheduleField";
import { Select } from "../../Select";

const MODES: { id: SyncMode; label: string; help: string }[] = [
  { id: "full", label: "Replace", help: "Copy the whole table every run." },
  { id: "append", label: "Append new rows", help: "Add rows with a newer cursor value." },
  { id: "merge", label: "Upsert changes", help: "New and changed rows replace old ones." },
];

const CELL = /^[A-Z]{1,3}[1-9][0-9]{0,6}$/;
/** Guide sections for sources whose schema is typed in (a sheet link, a property ID). */
const PROMPT_GUIDE: Record<string, string> = { "google-sheets": "sheets-share", ga4: "ga4-property" };

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 24);
}

function defaults(t: DiscoveredTable): Pick {
  return { selected: false, mode: t.suggestedMode, cursor: t.suggestedCursor, key: null,
           startCell: t.startCell ?? "A1", values: "text" };
}

function restored(t: TableSync, base: Pick): Pick {
  const o = t.options;
  return { ...base, selected: true, mode: t.mode, cursor: t.cursor, key: t.key?.[0] ?? null,
           startCell: o?.startCell ?? base.startCell,
           values: o?.types === "auto" ? (o.dates === "mdy" ? "auto_mdy" : "auto_dmy") : "text" };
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
  const [schemaText, setSchemaText] = useState("");
  const [prefix, setPrefix] = useState("");
  const [prefixTouched, setPrefixTouched] = useState(false);
  const [discovery, setDiscovery] = useState<Discovery | null>(null);
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  // Report sources (GA4): ready-made and custom reports.
  const [reports, setReports] = useState<Record<string, ReportPick>>({});
  const [customs, setCustoms] = useState<string[]>([]);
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
          setSchemaText(c.config.schema);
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
    setReports({});
    setCustoms([]);
    setLoadingTables(true);
    setError("");
    api.discover(sourceId, schema)
      .then((found) => {
        if (!current) return;
        setDiscovery(found);
        const next: Record<string, Pick> = {};
        for (const t of found.tables) next[t.name] = defaults(t);
        for (const t of saved ?? []) {
          if (next[t.name]) next[t.name] = restored(t, next[t.name]);
        }
        setPicks(next);
        if (found.reportFields) {
          const byName = Object.fromEntries((saved ?? []).map((t) => [t.name, t]));
          const all: Record<string, ReportPick> = {};
          for (const t of found.tables) {
            const was = byName[t.name];
            all[t.name] = { selected: !!was && !was.options?.metrics, mode: was?.mode ?? "merge",
                            startDate: was?.options?.startDate ?? "" };
          }
          const custom = (saved ?? []).filter((t) => t.options?.metrics?.length);
          for (const t of custom) {
            all[t.name] = { selected: true, mode: t.mode, startDate: t.options?.startDate ?? "",
                            custom: { dimensions: t.options?.dimensions ?? [],
                                      metrics: t.options?.metrics ?? [] } };
          }
          setReports(all);
          setCustoms(custom.map((t) => t.name));
        }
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
  const isReport = !!discovery?.reportFields;
  const canMerge = destination?.supportedModes?.includes("merge") ?? true;
  const chosenReports = Object.entries(reports).filter(([, p]) => p.selected);
  // Reports need no cursor or start cell checks: `date` is their cursor.
  const chosen = isReport ? [] : Object.entries(picks).filter(([, p]) => p.selected);
  const selectedCount = isReport ? chosenReports.length : chosen.length;
  const unsupportedMode = !canMerge && [...chosen, ...chosenReports].some(([, p]) => p.mode === "merge");
  const keyed = !!discovery?.tables.some((t) => t.keyed);
  const incrementalFiles = !!discovery?.tables.some((t) => t.incrementalFiles);
  const missingCursor = chosen.filter(([name, p]) => p.mode !== "full"
    && (keyed ? p.mode === "merge" && !p.key
      : !discovery?.tables.find((t) => t.name === name)?.incrementalFiles && !p.cursor))
    .map(([n]) => n);
  const badCell = chosen.filter(([, p]) => keyed && !CELL.test(p.startCell)).map(([n]) => n);
  const allVisibleSelected = tables.length > 0 && tables.every((t) => picks[t.name]?.selected);

  function loadSchema() {
    if (!schemaText.trim()) return;
    setSaved(null);
    setSchema(schemaText.trim());
  }

  function updateReport(table: string, patch: Partial<ReportPick>) {
    setReports((all) => ({ ...all, [table]: { ...all[table], ...patch } }));
  }

  function addReport(table: string, dimensions: string[], metrics: string[]) {
    setReports((all) => ({ ...all, [table]: { selected: true, mode: "merge", startDate: "",
                                              custom: { dimensions, metrics } } }));
    setCustoms((all) => [...all, table]);
  }

  function removeReport(table: string) {
    setReports(({ [table]: _, ...rest }) => rest);
    setCustoms((all) => all.filter((n) => n !== table));
  }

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
        tables: isReport ? chosenReports.map(([table, p]): TableSync => {
          const options = { ...(p.startDate ? { startDate: p.startDate } : {}), ...p.custom };
          return { name: table, mode: p.mode, cursor: p.mode === "full" ? null : "date",
                   ...(Object.keys(options).length ? { options } : {}) };
        }) : chosen.map(([table, p]): TableSync => keyed ? {
          name: table, mode: p.mode, cursor: null,
          key: p.mode === "merge" && p.key ? [p.key] : [],
          options: { startCell: p.startCell, types: p.values === "text" ? "text" : "auto",
                     dates: p.values === "auto_mdy" ? "mdy" : "dmy" },
        } : { name: table, mode: p.mode,
          cursor: p.mode === "full"
            || discovery.tables.find((t) => t.name === table)?.incrementalFiles ? null : p.cursor }),
      },
    };
    try {
      const result = id ? await api.updateConnection(id, body) : await api.createConnection(body);
      go(`/connections/${result.id}`);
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
        <a href="/connections" className="back">← Connections</a>
        <h1>New connection</h1>
        <section className="card empty-state">
          <p>A connection needs a source and a destination first.</p>
          {canManageConnectors ? (
            <div className="row wrap">
              {!sources.length && <button className="primary" onClick={() => go("/sources/new")}>
                Add a source</button>}
              {!destinations.length && <button onClick={() => go("/destinations/new")}>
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
        <a href={id ? `/connections/${id}` : "/connections"} className="back">
          ← {id ? "Connection" : "Connections"}</a>
        <div className="row wrap">
          <h1>{id ? "Edit connection" : "New connection"}</h1>
          <span className="grow-right"><GuideButton anchor="connections" /></span>
        </div>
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
                <Select value={sourceId ? String(sourceId) : ""} placeholder="Choose a source"
                        ariaLabel="Source" onChange={(v) => {
                          setSourceId(Number(v) || null);
                          setSchema(undefined);
                          setSaved(null);
                        }}
                        options={(sources ?? []).map((s) => ({
                          value: String(s.id), label: s.name, hint: s.typeTitle,
                          icon: <TypeMark type={s.type} /> }))} />
              </span>
              {fieldErrors.sourceId && <span className="field-error">{fieldErrors.sourceId}</span>}
            </label>
            <label>
              <span>Destination</span>
              <span className="row connector-select">
                <Select value={destinationId ? String(destinationId) : ""}
                        placeholder="Choose a destination" ariaLabel="Destination"
                        onChange={(v) => setDestinationId(Number(v) || null)}
                        options={(destinations ?? []).map((d) => ({
                          value: String(d.id), label: d.name, hint: d.typeTitle,
                          icon: <TypeMark type={d.type} /> }))} />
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
                {destination ? <>Tables land in {destination.type === "s3" ? "folder"
                  : destination.type === "bigquery" ? "dataset" : "schema"}{" "}
                  <code>{destination.schema}</code> as{" "}
                  <code>{prefix}orders</code>.</> : "Keeps tables from different sources apart."}
              </span>
              {fieldErrors.tablePrefix && <span className="field-error">{fieldErrors.tablePrefix}</span>}
            </label>
          </div>
        </section>

        <section className="card flush connection-tables">
          <div className="table-tools">
            <h3>Tables</h3>
            {discovery && (discovery.schemas.length > 1 || discovery.schemaLabels) && (
              <Select ariaLabel="Schema" value={discovery.schema} className="auto"
                      onChange={(v) => { setSchema(v); setSaved(null); }}
                      options={discovery.schemas.map((s) => (
                        { value: s, label: discovery.schemaLabels?.[s] ?? s }))} />
            )}
            <input className="auto" placeholder="Filter tables" value={filter}
                   onChange={(e) => setFilter(e.target.value)} aria-label="Filter tables" />
            <span className="muted small grow-right">{selectedCount} selected</span>
          </div>
          {discovery?.schemaPrompt && (
            <div className="schema-prompt pad">
              <label>
                <span>{discovery.schemaPrompt.label}</span>
                <span className="row">
                  <input value={schemaText} placeholder={discovery.schemaPrompt.placeholder}
                         onChange={(e) => setSchemaText(e.target.value)}
                         onKeyDown={(e) => {
                           // Enter loads the tabs; it must not submit the connection form.
                           if (e.key === "Enter") { e.preventDefault(); loadSchema(); }
                         }} />
                  <button type="button" disabled={!schemaText.trim()} onClick={loadSchema}>
                    {discovery.schemaPrompt.action ?? "Load"}</button>
                </span>
                <span className="muted small">{discovery.schemaPrompt.help}</span>
                {source && PROMPT_GUIDE[source.type] && (
                  <span><GuideButton variant="link" anchor={PROMPT_GUIDE[source.type]}
                                     label="Show me how" /></span>
                )}
              </label>
            </div>
          )}
          {!sourceId ? <p className="muted pad">Choose a source to see its tables.</p>
            : loadingTables ? <p className="muted pad">Reading tables…</p>
            : !discovery ? null
            : isReport && discovery.reportFields ? (
              <ReportTables tables={tables} customs={customs} picks={reports}
                            fields={discovery.reportFields} defaultStart={discovery.defaultStart}
                            canMerge={canMerge}
                            update={updateReport} add={addReport} remove={removeReport} />
            )
            : discovery.tables.length === 0 ? (discovery.schemaPrompt ? null
              : <p className="muted pad">No tables in this schema.</p>)
            : keyed ? <SheetTables tables={tables} picks={picks} update={update}
                                   canMerge={canMerge}
                                   allSelected={allVisibleSelected} /> : (
              <table className="table sync-table">
                <thead>
                  <tr>
                    <th className="check-col">
                      <input type="checkbox" checked={allVisibleSelected} aria-label="Select all"
                             onChange={(e) => tables.forEach((t) =>
                               update(t.name, { selected: e.target.checked }))} />
                    </th>
                    <th>Table</th><th>How to sync</th>
                    <th>{incrementalFiles ? "Incremental by" : "Cursor column"}</th>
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
                          <Select value={p.mode} disabled={!p.selected || t.supportedModes?.length === 1}
                                  ariaLabel={`Mode for ${t.name}`}
                                  onChange={(v) => update(t.name, { mode: v as SyncMode,
                                    cursor: p.cursor ?? t.suggestedCursor })}
                                  options={MODES.filter((m) => !t.supportedModes || t.supportedModes.includes(m.id))
                                    .map((m) => ({
                                      value: m.id,
                                      label: t.incrementalFiles && m.id === "append"
                                        ? "Append new or changed files"
                                        : `${m.label}${m.id === "merge" && !t.primaryKey.length ? " (needs a key)" : ""}`,
                                      disabled: m.id === "merge" && (!canMerge || !t.primaryKey.length) }))} />
                        </td>
                        <td>
                          {p.mode === "full" ? <span className="muted small">Not needed</span>
                            : t.incrementalFiles ? <span className="muted small">File modified time</span> : (
                            <Select value={p.cursor ?? ""} disabled={!p.selected}
                                    ariaLabel={`Cursor for ${t.name}`} placeholder="Choose a column"
                                    onChange={(v) => update(t.name, { cursor: v || null })}
                                    options={t.columns.map((c) => (
                                      { value: c.name, label: c.name, hint: c.type.toLowerCase() }))} />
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
            {isReport ? (
              <dl>
                {canMerge && <div><dt className="small">Upsert by day</dt>
                  <dd className="muted small">Each run loads new days and the last two days again,
                    because GA4 keeps updating them. Numbers end up as in GA4.</dd></div>}
                <div><dt className="small">Replace</dt>
                  <dd className="muted small">Each run reloads every day from the start date.</dd></div>
                <div><dt className="small">Load from</dt>
                  <dd className="muted small">The first day of the first run. Empty: the last
                    365 days.</dd></div>
                <div><dt className="small">Custom report</dt>
                  <dd className="muted small">Choose dimensions and metrics of the property. Rows are
                    per day; the dimensions are the key.</dd></div>
              </dl>
            ) : incrementalFiles ? (
              <dl>
                <div><dt className="small">Replace</dt>
                  <dd className="muted small">Read every matching file and replace the table on
                    each run.</dd></div>
                <div><dt className="small">Append new or changed files</dt>
                  <dd className="muted small">Use each file's last-modified time to pick up files
                    added or updated since the previous run. Updated files are appended again.</dd></div>
                <div><dt className="small">One pattern, one table</dt>
                  <dd className="muted small">All matching files are combined. Use compatible
                    columns across those files.</dd></div>
              </dl>
            ) : keyed ? (
              <dl>
                <div><dt className="small">Replace</dt>
                  <dd className="muted small">Each run rebuilds the table from the tab.</dd></div>
                {canMerge && <div><dt className="small">Update by key</dt>
                  <dd className="muted small">New rows are added and rows whose key already exists
                    are replaced. Each key must appear once in the tab.</dd></div>}
                <div><dt className="small">Start cell</dt>
                  <dd className="muted small">Where the column names are, such as A3 when two title
                    rows come first.</dd></div>
                <div><dt className="small">Values</dt>
                  <dd className="muted small">Keep text as is, or turn number and date columns into
                    numbers and dates. Codes such as 001 stay text.</dd></div>
              </dl>
            ) : (
              <>
                <dl>
                  {MODES.filter((mode) => canMerge || mode.id !== "merge").map((mode) => (
                    <div key={mode.id}>
                      <dt className="small">{mode.label}</dt>
                      <dd className="muted small">{mode.help}</dd>
                    </div>
                  ))}
                </dl>
                <p className="muted small">
                  Append needs a cursor such as <code>updated_at</code>.
                  {canMerge && " Upsert needs a cursor and a primary key."}
                </p>
              </>
            )}
          </section>
        </aside>

        <div className="row between wrap connection-actions">
          <span className="small error-text">
            {unsupportedMode && "Choose a supported sync mode for the selected destination. "}
            {missingCursor.length > 0 && (keyed ? `Choose the key column for: ${missingCursor.join(", ")}`
              : `Choose a cursor column for: ${missingCursor.join(", ")}`)}
            {badCell.length > 0 && ` Use a start cell such as A1 for: ${badCell.join(", ")}`}
          </span>
          <button className="primary" disabled={busy || !name.trim() || !selectedCount
                                                 || unsupportedMode || missingCursor.length > 0 || badCell.length > 0
                                                 || !destinationId}>
            {busy ? "Saving…" : id ? "Save changes" : "Create connection"}
          </button>
        </div>
      </form>
    </div>
  );
}
