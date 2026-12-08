import { type FormEvent, useEffect, useMemo, useState } from "react";
import {
  api, ApiError, type ConnectionInfo, type ConnectionInput, type ConnectorOption,
  type DiscoveredTable, type Discovery, message, type Schedule, type TableSync,
} from "../../api";
import { go } from "../../components";
import { type ReportPick } from "./ReportTables";
import { type Pick as TablePick } from "./SheetTables";
import {
  ConnectionEditorForm, type ConnectionEditorSelection, MissingConnectorSetup,
} from "./ConnectionEditorForm";

const CELL = /^[A-Z]{1,3}[1-9][0-9]{0,6}$/;

export function ConnectionEditor({ id, duplicateId, canManageConnectors }: {
  readonly id?: number; readonly duplicateId?: number; readonly canManageConnectors: boolean;
}) {
  const loadId = id ?? duplicateId;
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
  const [picks, setPicks] = useState<Record<string, TablePick>>({});
  const [reports, setReports] = useState<Record<string, ReportPick>>({});
  const [customs, setCustoms] = useState<string[]>([]);
  const [saved, setSaved] = useState<TableSync[] | null>(null);
  const [schedule, setSchedule] = useState<Schedule | null>(loadId ? null : { kind: "manual" });
  const [filter, setFilter] = useState("");
  const [loadingTables, setLoadingTables] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    loadEditorData(loadId, duplicateId, {
      setSources, setDestinations, setName, setSourceId, setDestinationId, setSchema,
      setSchemaText, setPrefix, setPrefixTouched, setSaved, setSchedule, setError,
    });
  }, [loadId, duplicateId]);

  useTableDiscovery(sourceId, schema, saved, {
    setDiscovery, setPicks, setReports, setCustoms, setLoadingTables, setError,
  });

  const source = sources?.find((item) => item.id === sourceId);
  const destination = destinations?.find((item) => item.id === destinationId);
  useDefaultPrefix(source, destination, prefixTouched, name, setPrefix, setName);

  const tables = useMemo(() => (discovery?.tables ?? [])
    .filter((table) => table.name.toLowerCase().includes(filter.toLowerCase())), [discovery, filter]);
  const selection = selectTables(discovery, tables, picks, reports, destination);

  const updateReport = (table: string, patch: Partial<ReportPick>) => {
    setReports((all) => ({ ...all, [table]: { ...all[table], ...patch } }));
  };
  const addReport = (table: string, dimensions: string[], metrics: string[]) => {
    setReports((all) => ({ ...all, [table]: { selected: true, mode: "merge", startDate: "",
                                              custom: { dimensions, metrics } } }));
    setCustoms((all) => [...all, table]);
  };
  const removeReport = (table: string) => {
    setReports(({ [table]: _, ...rest }) => rest);
    setCustoms((all) => all.filter((item) => item !== table));
  };
  const update = (table: string, patch: Partial<TablePick>) => {
    setPicks((all) => ({ ...all, [table]: { ...all[table], ...patch } }));
  };
  const onSourceChange = (value: string) => {
    setSourceId(Number(value) || null);
    setSchema(undefined);
    setSaved(null);
  };
  const onPrefixChange = (value: string) => {
    setPrefix(value);
    setPrefixTouched(true);
  };
  const onSchemaChange = (value: string) => {
    setSchema(value);
    setSaved(null);
  };
  const onLoadSchema = () => loadSchema(schemaText, setSchema, setSaved);
  const onSubmit = (event: FormEvent) => submitConnection(event, {
    id, name, sourceId, destinationId, schedule, discovery, prefix, selection,
    setBusy, setError, setFieldErrors,
  });

  if (sources && destinations && (!sources.length || !destinations.length)) {
    return <MissingConnectorSetup sources={sources} destinations={destinations}
                                  canManageConnectors={canManageConnectors} />;
  }

  return <ConnectionEditorForm
    id={id} duplicateId={duplicateId} loadId={loadId} canManageConnectors={canManageConnectors}
    sources={sources ?? []} destinations={destinations ?? []} name={name} sourceId={sourceId}
    destinationId={destinationId} prefix={prefix} schemaText={schemaText} discovery={discovery}
    picks={picks} reports={reports} customs={customs} tables={tables} filter={filter}
    loadingTables={loadingTables} busy={busy} error={error} fieldErrors={fieldErrors}
    schedule={schedule} selection={selection} onNameChange={setName} onSourceChange={onSourceChange}
    onDestinationChange={(value) => setDestinationId(Number(value) || null)}
    onPrefixChange={onPrefixChange} onSchemaChange={onSchemaChange}
    onSchemaTextChange={setSchemaText} onLoadSchema={onLoadSchema}
    onFilterChange={setFilter} onUpdate={update} onUpdateReport={updateReport}
    onAddReport={addReport} onRemoveReport={removeReport} onScheduleChange={setSchedule}
    onSubmit={onSubmit}
  />;
}

interface EditorSetters {
  setSources: (value: ConnectorOption[]) => void;
  setDestinations: (value: ConnectorOption[]) => void;
  setName: (value: string) => void;
  setSourceId: (value: number | null) => void;
  setDestinationId: (value: number | null) => void;
  setSchema: (value: string | undefined) => void;
  setSchemaText: (value: string) => void;
  setPrefix: (value: string) => void;
  setPrefixTouched: (value: boolean) => void;
  setSaved: (value: TableSync[] | null) => void;
  setSchedule: (value: Schedule | null) => void;
  setError: (value: string) => void;
}

function loadEditorData(loadId: number | undefined, duplicateId: number | undefined,
                        setters: EditorSetters) {
  Promise.all([
    api.connectionOptions(),
    loadId ? api.connection(loadId) : Promise.resolve(null),
    duplicateId ? api.connections() : Promise.resolve([]),
  ]).then(([options, connection, existing]) => {
    setters.setSources(options.sources);
    setters.setDestinations(options.destinations);
    if (connection) {
      setLoadedConnection(connection, duplicateId, existing, setters);
    } else {
      setDefaultConnectors(options.sources, options.destinations, setters);
    }
  }).catch((cause) => setters.setError(message(cause)));
}

function setLoadedConnection(connection: ConnectionInfo, duplicateId: number | undefined,
                             existing: ConnectionInfo[], setters: EditorSetters) {
  setters.setName(duplicateId ? copyName(connection.name, existing) : connection.name);
  setters.setSourceId(connection.source.id);
  setters.setDestinationId(connection.destination.id);
  setters.setSchema(connection.config.schema);
  setters.setSchemaText(connection.config.schema);
  setters.setPrefix(connection.config.tablePrefix);
  setters.setPrefixTouched(true);
  setters.setSaved(connection.config.tables);
  setters.setSchedule(duplicateId ? { kind: "manual" } : connection.schedule);
}

function setDefaultConnectors(sources: ConnectorOption[], destinations: ConnectorOption[],
                              setters: EditorSetters) {
  if (sources.length === 1) setters.setSourceId(sources[0].id);
  if (destinations.length === 1) setters.setDestinationId(destinations[0].id);
}

interface DiscoverySetters {
  setDiscovery: (value: Discovery | null) => void;
  setPicks: (value: Record<string, TablePick>) => void;
  setReports: (value: Record<string, ReportPick>) => void;
  setCustoms: (value: string[]) => void;
  setLoadingTables: (value: boolean) => void;
  setError: (value: string) => void;
}

function useTableDiscovery(sourceId: number | null, schema: string | undefined,
                           saved: TableSync[] | null, setters: DiscoverySetters) {
  useEffect(() => {
    if (!sourceId) return;
    let current = true;
    setters.setDiscovery(null);
    setters.setPicks({});
    setters.setReports({});
    setters.setCustoms([]);
    setters.setLoadingTables(true);
    setters.setError("");
    api.discover(sourceId, schema)
      .then((found) => {
        if (!current) return;
        setters.setDiscovery(found);
        const restored = restoreDiscovery(found, saved ?? []);
        setters.setPicks(restored.picks);
        setters.setReports(restored.reports);
        setters.setCustoms(restored.customs);
      })
      .catch((cause) => { if (current) setters.setError(message(cause)); })
      .finally(() => { if (current) setters.setLoadingTables(false); });
    return () => { current = false; };
  }, [sourceId, schema]);
}

function restoreDiscovery(found: Discovery, saved: TableSync[]) {
  const picks: Record<string, TablePick> = {};
  for (const table of found.tables) picks[table.name] = defaultPick(table);
  for (const table of saved) {
    if (picks[table.name]) picks[table.name] = restoredPick(table, picks[table.name]);
  }
  const reports: Record<string, ReportPick> = {};
  const customs: string[] = [];
  if (found.reportFields) {
    const byName = Object.fromEntries(saved.map((table) => [table.name, table]));
    for (const table of found.tables) {
      const was = byName[table.name];
      reports[table.name] = { selected: !!was && !was.options?.metrics, mode: was?.mode ?? "merge",
                              startDate: was?.options?.startDate ?? "" };
    }
    const customReports = saved.filter((table) => table.options?.metrics?.length);
    for (const table of customReports) {
      reports[table.name] = { selected: true, mode: table.mode, startDate: table.options?.startDate ?? "",
                              custom: { dimensions: table.options?.dimensions ?? [],
                                        metrics: table.options?.metrics ?? [] } };
    }
    customs.push(...customReports.map((table) => table.name));
  }
  return { picks, reports, customs };
}

function defaultPick(table: DiscoveredTable): TablePick {
  return { selected: false, mode: table.suggestedMode, cursor: table.suggestedCursor, key: null,
           startCell: table.startCell ?? "A1", values: "text" };
}

function restoredPick(table: TableSync, base: TablePick): TablePick {
  const options = table.options;
  return { ...base, selected: true, mode: table.mode, cursor: table.cursor, key: table.key?.[0] ?? null,
           startCell: options?.startCell ?? base.startCell,
           values: restoredValueType(options) };
}

function restoredValueType(options: TableSync["options"]): TablePick["values"] {
  if (options?.types !== "auto") return "text";
  if (options.dates === "mdy") return "auto_mdy";
  return "auto_dmy";
}

function selectTables(discovery: Discovery | null, tables: DiscoveredTable[],
                      picks: Record<string, TablePick>, reports: Record<string, ReportPick>,
                      destination?: ConnectorOption): ConnectionEditorSelection {
  const isReport = !!discovery?.reportFields;
  const canMerge = destination?.supportedModes?.includes("merge") ?? true;
  const chosenReports = Object.entries(reports).filter(([, pick]) => pick.selected);
  const chosen = isReport ? [] : Object.entries(picks).filter(([, pick]) => pick.selected);
  const selectedCount = isReport ? chosenReports.length : chosen.length;
  const unsupportedMode = !canMerge
    && [...chosen, ...chosenReports].some(([, pick]) => pick.mode === "merge");
  const keyed = !!discovery?.tables.some((table) => table.keyed);
  const incrementalFiles = !!discovery?.tables.some((table) => table.incrementalFiles);
  const missingCursor = chosen.filter(([name, pick]) => pick.mode !== "full"
    && (keyed ? pick.mode === "merge" && !pick.key
      : !discovery?.tables.find((table) => table.name === name)?.incrementalFiles && !pick.cursor))
    .map(([table]) => table);
  const badCell = chosen.filter(([, pick]) => keyed && !CELL.test(pick.startCell)).map(([table]) => table);
  const allVisibleSelected = tables.length > 0 && tables.every((table) => picks[table.name]?.selected);
  return { isReport, chosenReports, chosen, selectedCount, unsupportedMode, keyed,
           incrementalFiles, missingCursor, badCell, allVisibleSelected, canMerge };
}

function loadSchema(schemaText: string, setSchema: (value: string | undefined) => void,
                    setSaved: (value: TableSync[] | null) => void) {
  const schema = schemaText.trim();
  if (!schema) return;
  setSaved(null);
  setSchema(schema);
}

function submitConnection(event: FormEvent, values: {
  id?: number; name: string; sourceId: number | null; destinationId: number | null;
  schedule: Schedule | null; discovery: Discovery | null; prefix: string;
  selection: ConnectionEditorSelection; setBusy: (value: boolean) => void;
  setError: (value: string) => void; setFieldErrors: (value: Record<string, string>) => void;
}) {
  event.preventDefault();
  if (!values.sourceId || !values.destinationId || !values.discovery) return;
  values.setBusy(true);
  values.setError("");
  values.setFieldErrors({});
  const body = buildConnectionInput(values);
  void saveConnection(values.id, body, values.setError, values.setFieldErrors, values.setBusy);
}

function buildConnectionInput(values: {
  name: string; sourceId: number | null; destinationId: number | null; schedule: Schedule | null;
  discovery: Discovery | null; prefix: string; selection: ConnectionEditorSelection;
}): ConnectionInput {
  const { discovery, selection } = values;
  const tables = selection.isReport
    ? selection.chosenReports.map(([name, pick]) => makeReportSync(name, pick))
    : selection.chosen.map(([name, pick]) => makeTableSync(name, pick, selection.keyed,
      !!discovery?.tables.find((table) => table.name === name)?.incrementalFiles));
  return {
    name: values.name,
    sourceId: values.sourceId!,
    destinationId: values.destinationId!,
    schedule: values.schedule ?? { kind: "manual" },
    config: { schema: discovery!.schema, tablePrefix: values.prefix, tables },
  };
}

function makeReportSync(name: string, pick: ReportPick): TableSync {
  const options = { ...(pick.startDate ? { startDate: pick.startDate } : {}), ...pick.custom };
  return { name, mode: pick.mode, cursor: pick.mode === "full" ? null : "date",
           ...(Object.keys(options).length ? { options } : {}) };
}

function makeTableSync(name: string, pick: TablePick, keyed: boolean,
                       incrementalFiles: boolean): TableSync {
  if (!keyed) return { name, mode: pick.mode,
    cursor: pick.mode === "full" || incrementalFiles ? null : pick.cursor };
  return {
    name, mode: pick.mode, cursor: null,
    key: pick.mode === "merge" && pick.key ? [pick.key] : [],
    options: { startCell: pick.startCell, types: pick.values === "text" ? "text" : "auto",
               dates: pick.values === "auto_mdy" ? "mdy" : "dmy" },
  };
}

async function saveConnection(id: number | undefined, body: ConnectionInput,
                              setError: (value: string) => void,
                              setFieldErrors: (value: Record<string, string>) => void,
                              setBusy: (value: boolean) => void) {
  try {
    const result = id ? await api.updateConnection(id, body) : await api.createConnection(body);
    go(`/connections/${result.id}`);
  } catch (cause) {
    setError(message(cause));
    if (cause instanceof ApiError) setFieldErrors(cause.fields);
  } finally {
    setBusy(false);
  }
}

function useDefaultPrefix(source: ConnectorOption | undefined, destination: ConnectorOption | undefined,
                          prefixTouched: boolean, name: string,
                          setPrefix: (value: string) => void, setName: (value: string) => void) {
  useEffect(() => {
    if (!source || prefixTouched) return;
    setPrefix(`${slug(source.name)}_`);
    if (!name && destination) setName(`${source.name} to ${destination.name}`.slice(0, 64));
  }, [source, destination]);
}

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 24);
}

function copyName(name: string, existing: ConnectionInfo[]): string {
  const used = new Set(existing.map((connection) => connection.name.toLowerCase()));
  for (let number = 1; number <= existing.length + 1; number++) {
    const suffix = number === 1 ? " copy" : ` copy ${number}`;
    const candidate = `${name.slice(0, 64 - suffix.length).trimEnd()}${suffix}`;
    if (!used.has(candidate.toLowerCase())) return candidate;
  }
  const suffix = ` copy ${existing.length + 2}`;
  return `${name.slice(0, 64 - suffix.length).trimEnd()}${suffix}`;
}
