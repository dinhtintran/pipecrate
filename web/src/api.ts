export type Role = "viewer" | "editor" | "admin";

export const ROLE_LABEL: Record<Role, string> = { viewer: "Viewer", editor: "Editor", admin: "Admin" };

export interface User {
  username: string;
  role: Role;
  mustChangePassword: boolean;
  passwordChangedAt: string;
}

export interface ManagedUser extends User {
  id: number;
  createdAt: string;
}

interface TemporaryCredential {
  user: ManagedUser;
  temporaryPassword: string;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  database: boolean;
}

export interface FormField {
  name: string;
  label: string;
  kind: "text" | "number" | "password" | "select" | "file" | "textarea";
  required: boolean;
  default: string | number | null;
  help: string;
  placeholder: string;
  options: string[];
  secret: boolean;
  accept?: string;
  max_bytes?: number | null;
  encoding?: "text" | "base64";
  /** Shown only while the field `depends` has one of the values in `when`. */
  depends?: string;
  when?: string[];
  /** File fields that may also be pasted as text (a JSON key). */
  paste?: boolean;
  /** A heading id in the guide that explains how to get this value. */
  doc?: string;
}

export interface ConnectorType {
  id: string;
  title: string;
  description: string;
  available: boolean;
  fields: FormField[];
  namePlaceholder?: string | null;
}
export type DestinationType = ConnectorType;

export interface Catalog {
  types: ConnectorType[];
  platform?: { databases: string[] } | null;
}

export interface Check {
  id: string;
  label: string;
  ok: boolean;
  detail: string;
}

export interface TestOutcome {
  ok: boolean;
  message: string;
  checks: Check[];
}

export type Config = Record<string, string | number | boolean | null>;

/** A saved source, destination or notification channel. */
export interface Connector {
  id: number;
  name: string;
  type: string;
  typeTitle: string;
  config: Config;
  target: string;
  hasSecret: boolean;
  createdAt: string;
  updatedAt: string;
  lastTest: { at: string; ok: boolean; message: string } | null;
  test?: TestOutcome;
  /** Channels only: the last message sent. */
  lastSent?: { at: string; ok: boolean; message: string } | null;
  delivery?: { ok: boolean; message: string };
}
export type Destination = Connector;

export interface ConnectorInput {
  name: string;
  type: string;
  config: Config;
  secret: Record<string, string> | null;
}

export interface Column { name: string; type: string; nullable: boolean }
export interface DiscoveredTable {
  name: string;
  columns: Column[];
  primaryKey: string[];
  suggestedCursor: string | null;
  suggestedMode: SyncMode;
  supportedModes?: SyncMode[];
  /** The source has its own file-level cursor based on modification time. */
  incrementalFiles?: boolean;
  /** Spreadsheet-like sources: the tab's own name, the suggested start cell, and that
   * Update by key, start cell and typing apply. `problem` explains an unreadable tab. */
  title?: string;
  startCell?: string;
  keyed?: boolean;
  problem?: string;
}
export interface SchemaPrompt { label: string; placeholder: string; help: string; action?: string }
export interface Discovery {
  schemas: string[];
  schema: string;
  tables: DiscoveredTable[];
  /** Sources whose schema is typed in, such as a Google Sheet URL. */
  schemaPrompt?: SchemaPrompt;
  /** Readable names of the schemas, such as "Web (Shop)" for a GA4 property. */
  schemaLabels?: Record<string, string>;
  /** Report sources (GA4): the fields custom reports can use, and the default first day. */
  reportFields?: { dimensions: ReportField[]; metrics: ReportField[] };
  defaultStart?: string;
}
export interface ReportField { name: string; label: string; category: string }

export interface ConnectorOption {
  id: number;
  name: string;
  type: string;
  typeTitle: string;
  schema: string | null;
  supportedModes?: SyncMode[] | null;
}

interface ConnectionOptions {
  sources: ConnectorOption[];
  destinations: ConnectorOption[];
}

export type SyncMode = "full" | "append" | "merge";
export interface TableOptions {
  // Spreadsheets
  startCell?: string; types?: "text" | "auto"; dates?: "dmy" | "mdy";
  // Reports (GA4): the first day to load, and the fields of a custom report
  startDate?: string; dimensions?: string[]; metrics?: string[];
}
export interface TableSync {
  name: string;
  mode: SyncMode;
  cursor: string | null;
  key?: string[];
  options?: TableOptions;
}
export interface ConnectionConfig { schema: string; tablePrefix: string; tables: TableSync[] }

export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "skipped";

export type Schedule =
  | { kind: "manual" }
  | { kind: "every"; minutes: number }
  | { kind: "daily"; times: string[]; days: number[] }
  | { kind: "cron"; expression: string };

export interface SchedulePreview {
  schedule: Schedule;
  text: string;
  timezone: string;
  next: string[];
}
export interface RunInfo {
  id: number;
  kind: "connection" | "transformation";
  connectionId: number | null;
  connectionName: string | null;
  transformationId: number | null;
  transformationName: string | null;
  status: RunStatus;
  trigger: string;
  fullReload: boolean;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  durationSeconds: number | null;
  rowsLoaded: number | null;
  tables: Record<string, number>;
  error: string | null;
  log?: string;
}

export interface ConnectionInfo {
  id: number;
  name: string;
  config: ConnectionConfig;
  source: { id: number; name: string; type: string };
  destination: { id: number; name: string; type: string; schema: string | null };
  schedule: Schedule;
  scheduleText: string;
  paused: boolean;
  nextRunAt: string | null;
  timezone: string;
  createdAt: string;
  updatedAt: string;
  lastRun: RunInfo | null;
}

export interface ConnectionInput {
  name: string;
  sourceId: number;
  destinationId: number;
  config: ConnectionConfig;
  schedule: Schedule;
}

export type VizType = "bar" | "line" | "area" | "pie" | "table" | "kpi" | "text";
export type Aggregate = "sum" | "avg" | "min" | "max" | "count" | "count_distinct";
export interface Measure { agg: Aggregate; column?: string | null }
export interface TileSource {
  mode: "table" | "sql";
  schema?: string;
  table?: string;
  x?: string | null;
  bucket?: "day" | "week" | "month" | "quarter" | "year" | null;
  series?: string | null;
  measures?: Measure[];
  columns?: string[];
  sort?: "x" | "value_desc";
  limit?: number;
  sql?: string;
}
export interface Viz { type: VizType; stacked?: boolean; format?: "number" | "percent"; text?: string }
export interface Tile {
  id: number;
  title: string;
  source: TileSource | null;
  viz: Viz;
  width: 3 | 4 | 6 | 8 | 12;
  position: number;
}
export interface TileInput { title: string; source: TileSource | null; viz: Viz; width: number }
export interface DashboardSummary {
  id: number;
  name: string;
  description: string;
  tileCount: number;
  createdAt: string;
  updatedAt: string;
}
export interface DashboardInfo extends DashboardSummary { tiles: Tile[] }
export interface TileData extends SqlResult { sql?: string; cachedAt?: string }

export type TransformMode = "overwrite" | "append" | "merge";

export interface TransformationInfo {
  id: number;
  name: string;
  sql: string;
  schema: string;
  table: string;
  target: string;
  mode: TransformMode;
  keys: string[];
  schedule: Schedule;
  scheduleText: string;
  paused: boolean;
  timezone: string;
  nextRunAt: string | null;
  afterConnection: { id: number; name: string } | null;
  createdAt: string;
  updatedAt: string;
  lastRun: RunInfo | null;
}

export interface TransformationInput {
  name: string;
  sql: string;
  schema: string;
  table: string;
  mode: TransformMode;
  keys: string[];
  schedule: Schedule;
  afterConnectionId: number | null;
}

export interface TelegramChats {
  bot: string;
  chats: { id: string; title: string; type: string }[];
}

export interface SqlColumn { name: string; type: string }
export interface SqlResult {
  columns: SqlColumn[];
  rows: unknown[][];
  rowCount: number;
  truncated: boolean;
  elapsedMs: number;
}
export interface SqlTable { name: string; columns: SqlColumn[] }
export interface SqlSchemaTree {
  catalog: string;
  truncated: boolean;
  schemas: { name: string; tables: SqlTable[] }[];
}
export interface SavedQuery {
  id: number;
  name: string;
  sql: string;
  schema: string | null;
  createdAt: string;
  updatedAt: string;
}
export interface SavedQueryInput { name: string; sql: string; schema: string | null }

export type CellType = "sql" | "python";
export interface TableData {
  columns: SqlColumn[];
  rows: unknown[][];
  rowCount: number;
  truncated: boolean;
}
export type OutputItem =
  | { type: "stream"; name: "stdout" | "stderr"; text: string }
  | { type: "text"; text: string }
  | ({ type: "table" } & TableData)
  | { type: "image"; mime: string; data: string }
  | { type: "error"; ename: string; evalue: string; traceback: string;
      line?: number | null; column?: number | null };
export interface CellOutput {
  status: "ok" | "error" | "aborted";
  items: OutputItem[];
  elapsedMs: number;
  executionCount?: number | null;
  /** Python only: "restarted" when the earlier session had stopped. */
  session?: "new" | "same" | "restarted";
}
export interface Cell {
  id: string;
  type: CellType;
  source: string;
  schema: string | null;
  output: CellOutput | null;
}
export interface PythonStatus { available: boolean; state: "off" | "idle" | "busy" }
export interface NotebookInfo {
  id: number;
  name: string;
  cells: Cell[];
  createdAt: string;
  updatedAt: string;
  python: PythonStatus;
}
export interface NotebookSummary {
  id: number;
  name: string;
  cellCount: number;
  kinds: CellType[];
  updatedAt: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string,
              public fields: Record<string, string> = {},
              public detail: Record<string, unknown> = {}) {
    super(message);
  }
}

export interface RunQuery {
  offset?: number;
  limit?: number;
  connection?: number;
  transformation?: number;
  kind?: string;
  trigger?: string;
  status?: string;
  q?: string;
}
export interface RunPage {
  runs: RunInfo[];
  total: number;
  /** Runs in each status (queued ones count as running), without the status filter. */
  statusCounts: Record<"running" | "succeeded" | "skipped" | "failed" | "cancelled", number>;
  offset: number;
  limit: number;
}

export const SESSION_EXPIRED = "pipecrate:session-expired";

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      "X-PipeCrate-Client": "web",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/auth/login") {
      window.dispatchEvent(new Event(SESSION_EXPIRED));
    }
    const detail = data.detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      throw new ApiError(response.status, detail.message ?? "Request failed.", detail.fields ?? {},
                         detail);
    }
    const text = typeof detail === "string" ? detail
      : Array.isArray(detail) ? "Please check the form and try again."
      : `Request failed (${response.status}).`;
    throw new ApiError(response.status, text);
  }
  return data as T;
}

export const api = {
  health: () => request<Health>("GET", "/api/health"),
  me: () => request<User>("GET", "/api/auth/me"),
  login: (username: string, password: string) =>
    request<User>("POST", "/api/auth/login", { username, password }),
  logout: () => request<void>("POST", "/api/auth/logout"),
  changePassword: (current: string, next: string) =>
    request<User>("POST", "/api/auth/password", { current, new: next }),

  users: () => request<ManagedUser[]>("GET", "/api/users"),
  addUser: (username: string, role: Role) =>
    request<TemporaryCredential>("POST", "/api/users", { username, role }),
  changeRole: (id: number, role: Role) =>
    request<ManagedUser>("PUT", `/api/users/${id}`, { role }),
  resetUserPassword: (id: number) =>
    request<TemporaryCredential>("POST", `/api/users/${id}/reset-password`),
  deleteUser: (id: number) => request<void>("DELETE", `/api/users/${id}`),

  connectors: connectorApi,
  discover: (sourceId: number, schema?: string) =>
    request<Discovery>("GET", `/api/connections/sources/${sourceId}/discover`
      + (schema ? `?schema=${encodeURIComponent(schema)}` : "")),

  connectionOptions: () => request<ConnectionOptions>("GET", "/api/connections/options"),
  connections: () => request<ConnectionInfo[]>("GET", "/api/connections"),
  connection: (id: number) => request<ConnectionInfo>("GET", `/api/connections/${id}`),
  createConnection: (body: ConnectionInput) =>
    request<ConnectionInfo>("POST", "/api/connections", body),
  updateConnection: (id: number, body: ConnectionInput) =>
    request<ConnectionInfo>("PUT", `/api/connections/${id}`, body),
  deleteConnection: (id: number) => request<void>("DELETE", `/api/connections/${id}`),
  startRun: (connectionId: number, fullReload = false) =>
    request<RunInfo>("POST", `/api/connections/${connectionId}/runs`, { fullReload }),
  runs: (connectionId?: number, limit = 50) =>
    request<RunInfo[]>("GET", `/api/runs?limit=${limit}`
      + (connectionId ? `&connection=${connectionId}` : "")),
  runPage: (query: RunQuery) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
    }
    return request<RunPage>("GET", `/api/runs/page?${params}`);
  },
  run: (id: number) => request<RunInfo>("GET", `/api/runs/${id}`),
  cancelRun: (id: number) => request<RunInfo>("POST", `/api/runs/${id}/cancel`),
  pause: (id: number) => request<ConnectionInfo>("POST", `/api/connections/${id}/pause`),
  resume: (id: number) => request<ConnectionInfo>("POST", `/api/connections/${id}/resume`),
  dashboards: () => request<DashboardSummary[]>("GET", "/api/dashboards"),
  dashboard: (id: number) => request<DashboardInfo>("GET", `/api/dashboards/${id}`),
  createDashboard: (body: { name: string; description?: string }) =>
    request<DashboardInfo>("POST", "/api/dashboards", body),
  updateDashboard: (id: number, body: { name: string; description: string }) =>
    request<DashboardInfo>("PUT", `/api/dashboards/${id}`, body),
  deleteDashboard: (id: number) => request<void>("DELETE", `/api/dashboards/${id}`),
  addTile: (id: number, body: TileInput) =>
    request<Tile>("POST", `/api/dashboards/${id}/tiles`, body),
  updateTile: (id: number, tileId: number, body: TileInput) =>
    request<Tile>("PUT", `/api/dashboards/${id}/tiles/${tileId}`, body),
  deleteTile: (id: number, tileId: number) =>
    request<void>("DELETE", `/api/dashboards/${id}/tiles/${tileId}`),
  orderTiles: (id: number, tiles: { id: number; width?: number }[]) =>
    request<DashboardInfo>("PUT", `/api/dashboards/${id}/order`, { tiles }),
  tileData: (id: number, tileId: number, refresh = false) =>
    request<TileData>("GET", `/api/dashboards/${id}/tiles/${tileId}/data${refresh ? "?refresh=true" : ""}`),
  previewTile: (source: TileSource, viz: Viz) =>
    request<TileData>("POST", "/api/tiles/preview", { source, viz }),
  transformations: () => request<TransformationInfo[]>("GET", "/api/transformations"),
  transformation: (id: number) =>
    request<TransformationInfo>("GET", `/api/transformations/${id}`),
  createTransformation: (body: TransformationInput) =>
    request<TransformationInfo>("POST", "/api/transformations", body),
  updateTransformation: (id: number, body: TransformationInput) =>
    request<TransformationInfo>("PUT", `/api/transformations/${id}`, body),
  deleteTransformation: (id: number) => request<void>("DELETE", `/api/transformations/${id}`),
  startTransformation: (id: number) =>
    request<RunInfo>("POST", `/api/transformations/${id}/runs`),
  transformationRuns: (id: number, limit = 25) =>
    request<RunInfo[]>("GET", `/api/runs?limit=${limit}&transformation=${id}`),
  pauseTransformation: (id: number) =>
    request<TransformationInfo>("POST", `/api/transformations/${id}/pause`),
  resumeTransformation: (id: number) =>
    request<TransformationInfo>("POST", `/api/transformations/${id}/resume`),
  previewSchedule: (schedule: Schedule) =>
    request<SchedulePreview>("POST", "/api/schedules/preview", { schedule }),

  sqlSchema: () => request<SqlSchemaTree>("GET", "/api/sql/schema"),
  runSql: (sql: string, schema: string | null, limit = 1000) =>
    request<SqlResult>("POST", "/api/sql/query", { sql, schema, limit }),
  queries: () => request<SavedQuery[]>("GET", "/api/queries"),
  query: (id: number) => request<SavedQuery>("GET", `/api/queries/${id}`),
  createQuery: (body: SavedQueryInput) => request<SavedQuery>("POST", "/api/queries", body),
  updateQuery: (id: number, body: SavedQueryInput) =>
    request<SavedQuery>("PUT", `/api/queries/${id}`, body),
  deleteQuery: (id: number) => request<void>("DELETE", `/api/queries/${id}`),

  notebooks: () => request<NotebookSummary[]>("GET", "/api/notebooks"),
  notebook: (id: number) => request<NotebookInfo>("GET", `/api/notebooks/${id}`),
  createNotebook: () => request<NotebookInfo>("POST", "/api/notebooks", {}),
  saveNotebook: (id: number, body: { name: string; cells: Cell[]; baseUpdatedAt: string }) =>
    request<NotebookInfo>("PUT", `/api/notebooks/${id}`, body),
  deleteNotebook: (id: number) => request<void>("DELETE", `/api/notebooks/${id}`),
  runCell: (id: number, cell: Pick<Cell, "type" | "source" | "schema">) =>
    request<CellOutput>("POST", `/api/notebooks/${id}/run`, cell),
  formatPython: (source: string) =>
    request<{ source: string }>("POST", "/api/notebooks/format", { source }),
  pythonStatus: (id: number) => request<PythonStatus>("GET", `/api/notebooks/${id}/python`),
  interruptPython: (id: number) =>
    request<PythonStatus>("POST", `/api/notebooks/${id}/python/interrupt`),
  restartPython: (id: number) =>
    request<PythonStatus>("POST", `/api/notebooks/${id}/python/restart`),

  sendTest: (channelId: number) =>
    request<Connector>("POST", `/api/channels/${channelId}/send-test`),
  telegramChats: (body: { botToken?: string; id?: number }) =>
    request<TelegramChats>("POST", "/api/channels/telegram/chats", body),
};

export type ConnectorKind = "sources" | "destinations" | "channels";

const SINGULAR: Record<ConnectorKind, string> = {
  sources: "source", destinations: "destination", channels: "channel",
};

/** Same endpoints for sources, destinations and notification channels. */
export function connectorApi(kind: ConnectorKind) {
  const singular = SINGULAR[kind];
  return {
    types: () => request<Catalog>("GET", `/api/${singular}-types`),
    list: () => request<Connector[]>("GET", `/api/${kind}`),
    get: (id: number) => request<Connector>("GET", `/api/${kind}/${id}`),
    create: (body: ConnectorInput) => request<Connector>("POST", `/api/${kind}`, body),
    update: (id: number, body: ConnectorInput) =>
      request<Connector>("PUT", `/api/${kind}/${id}`, body),
    remove: (id: number) => request<void>("DELETE", `/api/${kind}/${id}`),
    test: (id: number) => request<Connector>("POST", `/api/${kind}/${id}/test`),
    testInput: (body: Omit<ConnectorInput, "name"> & { id?: number }) =>
      request<TestOutcome>("POST", `/api/${kind}/test`, body),
  };
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
