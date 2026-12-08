import { type FormEvent } from "react";
import {
  type ConnectorOption, type DiscoveredTable, type Discovery, type Schedule, type SyncMode,
} from "../../api";
import { go, TypeMark } from "../../components";
import { GuideButton } from "../../docs/GuideButton";
import { Select } from "../../Select";
import { type ReportPick, ReportTables } from "./ReportTables";
import { type Pick as TablePick, SheetTables } from "./SheetTables";
import { ScheduleField } from "./ScheduleField";

const MODES: { id: SyncMode; label: string; help: string }[] = [
  { id: "full", label: "Replace", help: "Copy the whole table every run." },
  { id: "append", label: "Append new rows", help: "Add rows with a newer cursor value." },
  { id: "merge", label: "Upsert changes", help: "New and changed rows replace old ones." },
];

const PROMPT_GUIDE: Record<string, string> = { "google-sheets": "sheets-share", ga4: "ga4-property" };

export interface ConnectionEditorSelection {
  readonly isReport: boolean;
  readonly chosenReports: [string, ReportPick][];
  readonly chosen: [string, TablePick][];
  readonly selectedCount: number;
  readonly unsupportedMode: boolean;
  readonly keyed: boolean;
  readonly incrementalFiles: boolean;
  readonly missingCursor: string[];
  readonly badCell: string[];
  readonly allVisibleSelected: boolean;
  readonly canMerge: boolean;
}

export type ConnectionEditorFormProps = Readonly<{
  id?: number;
  duplicateId?: number;
  loadId?: number;
  canManageConnectors: boolean;
  sources: ConnectorOption[];
  destinations: ConnectorOption[];
  name: string;
  sourceId: number | null;
  destinationId: number | null;
  prefix: string;
  schemaText: string;
  discovery: Discovery | null;
  picks: Record<string, TablePick>;
  reports: Record<string, ReportPick>;
  customs: string[];
  tables: DiscoveredTable[];
  filter: string;
  loadingTables: boolean;
  busy: boolean;
  error: string;
  fieldErrors: Record<string, string>;
  schedule: Schedule | null;
  selection: ConnectionEditorSelection;
  onNameChange: (value: string) => void;
  onSourceChange: (value: string) => void;
  onDestinationChange: (value: string) => void;
  onPrefixChange: (value: string) => void;
  onSchemaChange: (value: string) => void;
  onSchemaTextChange: (value: string) => void;
  onLoadSchema: () => void;
  onFilterChange: (value: string) => void;
  onUpdate: (table: string, patch: Partial<TablePick>) => void;
  onUpdateReport: (table: string, patch: Partial<ReportPick>) => void;
  onAddReport: (table: string, dimensions: string[], metrics: string[]) => void;
  onRemoveReport: (table: string) => void;
  onScheduleChange: (schedule: Schedule) => void;
  onSubmit: (event: FormEvent) => void;
}>;

export function MissingConnectorSetup({
  sources, destinations, canManageConnectors,
}: Pick<ConnectionEditorFormProps, "sources" | "destinations" | "canManageConnectors">) {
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

export function ConnectionEditorForm(props: ConnectionEditorFormProps) {
  const source = props.sources.find((item) => item.id === props.sourceId);
  const destination = props.destinations.find((item) => item.id === props.destinationId);
  return (
    <div className="page">
      <EditorHeader id={props.id} duplicateId={props.duplicateId} loadId={props.loadId} />
      {props.error && <div className="banner error" role="alert">{props.error}</div>}
      <form className="settings-layout connection-form" onSubmit={props.onSubmit} noValidate>
        <EndpointFields {...props} destination={destination} />
        <ConnectionTables {...props} source={source} />
        <ConnectionSidebar {...props} />
        <EditorActions {...props} />
      </form>
    </div>
  );
}

function EditorHeader({ id, duplicateId, loadId }: {
  readonly id?: number; readonly duplicateId?: number; readonly loadId?: number;
}) {
  let title = "New connection";
  if (id) title = "Edit connection";
  else if (duplicateId) title = "Duplicate connection";
  return (
    <header className="page-head">
      <a href={loadId ? `/connections/${loadId}` : "/connections"} className="back">
        ← {loadId ? "Connection" : "Connections"}</a>
      <div className="row wrap">
        <h1>{title}</h1>
        <span className="grow-right"><GuideButton anchor="connections" /></span>
      </div>
      <p className="muted">Choose where data comes from, where it goes, and which tables to copy.</p>
    </header>
  );
}

function EndpointFields(props: ConnectionEditorFormProps & Readonly<{ destination?: ConnectorOption }>) {
  const { sources, sourceId, destinations, destinationId, name, prefix, fieldErrors, destination } = props;
  return (
    <section className="card form connection-endpoints">
      <h3>Source and destination</h3>
      <div className="fields">
        <label>
          <span>Source</span>
          <span className="row connector-select">
            <Select value={sourceId ? String(sourceId) : ""} placeholder="Choose a source"
                    ariaLabel="Source" onChange={props.onSourceChange}
                    options={sources.map((item) => ({
                      value: String(item.id), label: item.name, hint: item.typeTitle,
                      icon: <TypeMark type={item.type} />,
                    }))} />
          </span>
          {fieldErrors.sourceId && <span className="field-error">{fieldErrors.sourceId}</span>}
        </label>
        <label>
          <span>Destination</span>
          <span className="row connector-select">
            <Select value={destinationId ? String(destinationId) : ""}
                    placeholder="Choose a destination" ariaLabel="Destination"
                    onChange={props.onDestinationChange}
                    options={destinations.map((item) => ({
                      value: String(item.id), label: item.name, hint: item.typeTitle,
                      icon: <TypeMark type={item.type} />,
                    }))} />
          </span>
          {fieldErrors.destinationId && <span className="field-error">{fieldErrors.destinationId}</span>}
        </label>
        <label>
          <span>Name</span>
          <input value={name} maxLength={64} required placeholder="Shop to warehouse"
                 onChange={(event) => props.onNameChange(event.target.value)} />
          {fieldErrors.name && <span className="field-error">{fieldErrors.name}</span>}
        </label>
        <label>
          <span>Table name prefix</span>
          <input value={prefix} maxLength={32} placeholder="shop_"
                 onChange={(event) => props.onPrefixChange(event.target.value)} />
          <span className="muted small">
            {destination ? <>Tables land in {destinationScope(destination.type)}{" "}
              <code>{destination.schema}</code> as <code>{prefix}orders</code>.</>
              : "Keeps tables from different sources apart."}
          </span>
          {fieldErrors.tablePrefix && <span className="field-error">{fieldErrors.tablePrefix}</span>}
        </label>
      </div>
    </section>
  );
}

function ConnectionTables(props: ConnectionEditorFormProps & Readonly<{ source?: ConnectorOption }>) {
  const { discovery, filter, selection, fieldErrors } = props;
  return (
    <section className="card flush connection-tables">
      <div className="table-tools">
        <h3>Tables</h3>
        {discovery && (discovery.schemas.length > 1 || discovery.schemaLabels) && (
          <Select ariaLabel="Schema" value={discovery.schema} className="auto"
                  onChange={props.onSchemaChange}
                  options={discovery.schemas.map((schema) => (
                    { value: schema, label: discovery.schemaLabels?.[schema] ?? schema }))} />
        )}
        <input className="auto" placeholder="Filter tables" value={filter}
               onChange={(event) => props.onFilterChange(event.target.value)} aria-label="Filter tables" />
        <span className="muted small grow-right">{selection.selectedCount} selected</span>
      </div>
      <SchemaPrompt {...props} />
      <TableContents {...props} />
      {fieldErrors.tables && <p className="field-error pad">{fieldErrors.tables}</p>}
    </section>
  );
}

function SchemaPrompt(props: ConnectionEditorFormProps & Readonly<{ source?: ConnectorOption }>) {
  const prompt = props.discovery?.schemaPrompt;
  if (!prompt) return null;
  const guide = props.source && PROMPT_GUIDE[props.source.type];
  return (
    <div className="schema-prompt pad">
      <label>
        <span>{prompt.label}</span>
        <span className="row">
          <input value={props.schemaText} placeholder={prompt.placeholder}
                 onChange={(event) => props.onSchemaTextChange(event.target.value)}
                 onKeyDown={(event) => {
                   if (event.key === "Enter") {
                     event.preventDefault();
                     props.onLoadSchema();
                   }
                 }} />
          <button type="button" disabled={!props.schemaText.trim()} onClick={props.onLoadSchema}>
            {prompt.action ?? "Load"}</button>
        </span>
        <span className="muted small">{prompt.help}</span>
        {guide && <span><GuideButton variant="link" anchor={guide} label="Show me how" /></span>}
      </label>
    </div>
  );
}

function TableContents(props: ConnectionEditorFormProps) {
  const { discovery, sourceId, loadingTables, selection } = props;
  if (!sourceId) return <p className="muted pad">Choose a source to see its tables.</p>;
  if (loadingTables) return <p className="muted pad">Reading tables…</p>;
  if (!discovery) return null;
  if (discovery.reportFields) {
    return <ReportTableContents {...props} discovery={discovery} />;
  }
  if (!discovery.tables.length) {
    return discovery.schemaPrompt ? null : <p className="muted pad">No tables in this schema.</p>;
  }
  if (selection.keyed) return <SheetTableContents {...props} />;
  return <RegularTableContents {...props} />;
}

function ReportTableContents(props: ConnectionEditorFormProps & Readonly<{ discovery: Discovery }>) {
  const { discovery, customs, reports, selection } = props;
  if (!discovery.reportFields) return null;
  return <ReportTables tables={props.tables} customs={customs} picks={reports}
                       fields={discovery.reportFields} defaultStart={discovery.defaultStart}
                       canMerge={selection.canMerge} update={props.onUpdateReport}
                       add={props.onAddReport} remove={props.onRemoveReport} />;
}

function SheetTableContents(props: ConnectionEditorFormProps) {
  return <SheetTables tables={props.tables} picks={props.picks} update={props.onUpdate}
                      canMerge={props.selection.canMerge}
                      allSelected={props.selection.allVisibleSelected} />;
}

function RegularTableContents(props: ConnectionEditorFormProps) {
  const { tables, picks, selection } = props;
  return (
    <table className="table sync-table">
      <thead>
        <tr>
          <th className="check-col">
            <input type="checkbox" checked={selection.allVisibleSelected} aria-label="Select all"
                   onChange={(event) => tables.forEach((table) =>
                     props.onUpdate(table.name, { selected: event.target.checked }))} />
          </th>
          <th>Table</th><th>How to sync</th>
          <th>{selection.incrementalFiles ? "Incremental by" : "Cursor column"}</th>
        </tr>
      </thead>
      <tbody>
        {tables.map((table) => {
          const pick = picks[table.name];
          if (!pick) return null;
          return <RegularTableRow key={table.name} {...props} table={table} pick={pick} />;
        })}
      </tbody>
    </table>
  );
}

function RegularTableRow(props: ConnectionEditorFormProps & {
  readonly table: DiscoveredTable; readonly pick: TablePick;
}) {
  const { table, pick, selection, onUpdate } = props;
  return (
    <tr className={pick.selected ? "" : "dim"}>
      <td className="check-col">
        <input type="checkbox" checked={pick.selected} aria-label={`Sync ${table.name}`}
               onChange={(event) => onUpdate(table.name, { selected: event.target.checked })} />
      </td>
      <td>
        <strong>{table.name}</strong>
        <span className="muted small block">
          {table.columns.length} columns
          {table.primaryKey.length ? ` · key ${table.primaryKey.join(", ")}` : " · no primary key"}
        </span>
      </td>
      <td>
        <Select value={pick.mode} disabled={!pick.selected || table.supportedModes?.length === 1}
                ariaLabel={`Mode for ${table.name}`}
                onChange={(value) => onUpdate(table.name, {
                  mode: value as SyncMode, cursor: pick.cursor ?? table.suggestedCursor,
                })}
                options={MODES.filter((mode) => !table.supportedModes
                  || table.supportedModes.includes(mode.id)).map((mode) => ({
                  value: mode.id,
                  label: table.incrementalFiles && mode.id === "append"
                    ? "Append new or changed files"
                    : `${mode.label}${mode.id === "merge" && !table.primaryKey.length
                      ? " (needs a key)" : ""}`,
                  disabled: mode.id === "merge" && (!selection.canMerge || !table.primaryKey.length),
                }))} />
      </td>
      <td>
        {pick.mode === "full" ? <span className="muted small">Not needed</span>
          : table.incrementalFiles ? <span className="muted small">File modified time</span> : (
          <Select value={pick.cursor ?? ""} disabled={!pick.selected}
                  ariaLabel={`Cursor for ${table.name}`} placeholder="Choose a column"
                  onChange={(value) => onUpdate(table.name, { cursor: value || null })}
                  options={table.columns.map((column) => (
                    { value: column.name, label: column.name, hint: column.type.toLowerCase() }))} />
        )}
      </td>
    </tr>
  );
}

function ConnectionSidebar(props: ConnectionEditorFormProps) {
  return (
    <aside className="stack connection-sidebar" aria-label="Schedule and sync guide">
      {props.schedule && (
        <section className="card form">
          <ScheduleField value={props.schedule} onChange={props.onScheduleChange}
                         error={props.fieldErrors.schedule} />
        </section>
      )}
      <SyncGuide keyed={props.selection.keyed} isReport={!!props.discovery?.reportFields}
                 incrementalFiles={props.selection.incrementalFiles}
                 canMerge={props.selection.canMerge} />
    </aside>
  );
}

function SyncGuide({ keyed, isReport, incrementalFiles, canMerge }: {
  readonly keyed: boolean; readonly isReport: boolean; readonly incrementalFiles: boolean;
  readonly canMerge: boolean;
}) {
  let guide = <DefaultSyncGuide canMerge={canMerge} />;
  if (keyed) guide = <SheetSyncGuide canMerge={canMerge} />;
  if (incrementalFiles) guide = <FileSyncGuide />;
  if (isReport) guide = <ReportSyncGuide canMerge={canMerge} />;
  return (
    <section className="card settings-guide">
      <h3>Sync modes</h3>
      {guide}
    </section>
  );
}

function FileSyncGuide() {
  return (
    <dl>
      <div><dt className="small">Replace</dt>
        <dd className="muted small">Read every matching file and replace the table on each run.</dd></div>
      <div><dt className="small">Append new or changed files</dt>
        <dd className="muted small">Use each file's last-modified time to pick up files added
          or updated since the previous run. Updated files are appended again.</dd></div>
      <div><dt className="small">One pattern, one table</dt>
        <dd className="muted small">All matching files are combined. Use compatible columns
          across those files.</dd></div>
    </dl>
  );
}

function ReportSyncGuide({ canMerge }: Readonly<{ canMerge: boolean }>) {
  return (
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
  );
}

function SheetSyncGuide({ canMerge }: Readonly<{ canMerge: boolean }>) {
  return (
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
  );
}

function DefaultSyncGuide({ canMerge }: Readonly<{ canMerge: boolean }>) {
  const modes = MODES.filter((mode) => canMerge || mode.id !== "merge");
  return (
    <>
      <dl>
        {modes.map((mode) => (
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
  );
}

function EditorActions(props: ConnectionEditorFormProps) {
  const { id, busy, name, destinationId, selection } = props;
  return (
    <div className="row between wrap connection-actions">
      <span className="small error-text">{selectionMessage(selection)}</span>
      <button className="primary" disabled={busy || !name.trim() || !selection.selectedCount
        || selection.unsupportedMode || selection.missingCursor.length > 0
        || selection.badCell.length > 0 || !destinationId}>
        {saveButtonText(busy, id)}
      </button>
    </div>
  );
}

function destinationScope(type: string): string {
  if (type === "s3") return "folder";
  if (type === "bigquery") return "dataset";
  return "schema";
}

function saveButtonText(busy: boolean, id?: number): string {
  if (busy) return "Saving…";
  if (id) return "Save changes";
  return "Create connection";
}

function selectionMessage(selection: ConnectionEditorSelection): string {
  const messages: string[] = [];
  if (selection.unsupportedMode) {
    messages.push("Choose a supported sync mode for the selected destination.");
  }
  if (selection.missingCursor.length > 0) {
    const instruction = selection.keyed ? "Choose the key column" : "Choose a cursor column";
    messages.push(`${instruction} for: ${selection.missingCursor.join(", ")}`);
  }
  if (selection.badCell.length > 0) {
    messages.push(`Use a start cell such as A1 for: ${selection.badCell.join(", ")}`);
  }
  return messages.join(" ");
}
