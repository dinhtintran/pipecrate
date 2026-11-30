import {
  ArrowRight, Database, FlowArrow, Function, type Icon, TrayArrowDown,
} from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import {
  api, type ConnectionInfo, type ConnectorOption, type Health, message, type RunInfo,
  type TransformationInfo,
} from "../api";
import { at, go } from "../components";
import { RunsTable } from "./runs/RunPages";

interface Data {
  sources: ConnectorOption[];
  destinations: ConnectorOption[];
  connections: ConnectionInfo[];
  transformations: TransformationInfo[];
  runs: RunInfo[];
}

const DAY_MS = 24 * 3600 * 1000;

/** 1,234 / 12.3K / 4.5M: short enough for a tile, exact in the tooltip. */
function compact(n: number): string {
  return n < 10_000 ? n.toLocaleString()
    : new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

function Kpi({ label, value, note, alert, text, title }: {
  label: string; value: string; note: string; alert?: boolean; text?: boolean; title?: string;
}) {
  return (
    <div className={`kpi${alert ? " alert" : ""}`}>
      <span className="kpi-label">{label}</span>
      <span className={`kpi-value${text ? " text" : ""}`} title={title}>{value}</span>
      <span className="kpi-note">{note}</span>
    </div>
  );
}

export function Overview({ canManageConnectors }: { canManageConnectors: boolean }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(message(e)));
    Promise.all([api.connectionOptions(), api.connections(), api.transformations(),
                 api.runs(undefined, 200)])
      .then(([{ sources, destinations }, connections, transformations, runs]) =>
        setData({ sources, destinations, connections, transformations, runs }))
      .catch((e) => setError(message(e)));
  }, []);

  const since = Date.now() - DAY_MS;
  const recent = data?.runs.filter((r) => new Date(r.createdAt).getTime() >= since
    && r.status !== "skipped") ?? [];
  const failed = recent.filter((r) => r.status === "failed");
  const rows = recent.reduce((n, r) => n + (r.status === "succeeded" ? r.rowsLoaded ?? 0 : 0), 0);
  const upcoming = [...(data?.connections ?? []), ...(data?.transformations ?? [])]
    .filter((x) => !x.paused && x.nextRunAt)
    .sort((a, b) => a.nextRunAt!.localeCompare(b.nextRunAt!))[0];

  const synced = !!data?.runs.some((r) => r.status === "succeeded");
  const steps = [
    { title: "Add a destination", text: "Where loaded data is stored.",
      done: !!data?.destinations.length, href: "#/destinations" },
    { title: "Add a source", text: "A database such as PostgreSQL or MySQL.",
      done: !!data?.sources.length, href: "#/sources" },
    { title: "Create a connection", text: "Pick tables and how each one syncs.",
      done: !!data?.connections.length, href: "#/connections" },
    { title: "Run the first sync", text: "Open the connection and press Run now.",
      done: synced, href: "#/connections" },
  ];
  const setupDone = steps.every((s) => s.done);
  const counts: { label: string; href: string; icon: Icon; n?: number }[] = [
    { label: "Connections", href: "#/connections", icon: FlowArrow, n: data?.connections.length },
    { label: "Transformations", href: "#/transformations", icon: Function,
      n: data?.transformations.length },
    ...(canManageConnectors ? [
      { label: "Sources", href: "#/sources", icon: Database, n: data?.sources.length },
      { label: "Destinations", href: "#/destinations", icon: TrayArrowDown,
        n: data?.destinations.length },
    ] : []),
  ];

  return (
    <div className="page">
      <header className="page-head row">
        <h1>Overview</h1>
        <div className="row wrap">
          <button onClick={() => go("#/sql")}>Open SQL</button>
          <button className="primary" onClick={() => go("#/connections/new")}>New connection</button>
        </div>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}

      {canManageConnectors && data && !setupDone && (
        <section className="card">
          <h3>Set up your platform</h3>
          <p className="muted small">Four steps to the first tables in your lakehouse.</p>
          <ol className="checklist">
            {steps.map((step, i) => (
              <li key={step.title}>
                <span className={`check-num${step.done ? " done" : ""}`} aria-hidden>
                  {step.done ? "✓" : i + 1}
                </span>
                <div>
                  <a href={step.href}>{step.title}</a>
                  <div className="muted small">{step.text}</div>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      <section className="kpis" aria-label="Last 24 hours">
        <Kpi label="Runs, last 24 h" value={data ? recent.length.toLocaleString() : "–"}
             note={data ? `${recent.filter((r) => r.status === "succeeded").length} succeeded`
               : "Loading…"} />
        <Kpi label="Failed, last 24 h" value={data ? failed.length.toLocaleString() : "–"}
             alert={failed.length > 0}
             note={!data ? "Loading…" : failed.length ? `Latest: ${failed[0].connectionName
               ?? failed[0].transformationName}` : "No failures"} />
        <Kpi label="Rows written, last 24 h" value={data ? compact(rows) : "–"}
             title={rows.toLocaleString()} note="By connections and transformations" />
        <Kpi label="Next scheduled run" text
             value={upcoming ? at(upcoming.nextRunAt!, upcoming.timezone) : data ? "Nothing scheduled" : "–"}
             note={upcoming ? upcoming.name : "Add a schedule to run automatically"} />
      </section>

      <div className="grid main-side">
        <section className="card flush">
          <div className="table-tools">
            <h3>Recent runs</h3>
            <a href="#/runs" className="grow-right small row">All runs <ArrowRight size={13} /></a>
          </div>
          {data && data.runs.length > 0 ? <RunsTable runs={data.runs.slice(0, 8)} showConnection />
            : <p className="muted pad">{data ? "No runs yet." : "Loading…"}</p>}
        </section>
        <section className="card">
          <div className="row between">
            <h3>Platform</h3>
            {health ? (health.status === "ok"
              ? <span className="badge badge-ok">Healthy</span>
              : <span className="badge badge-error">Degraded</span>) : null}
          </div>
          <ul className="link-list">
            {counts.map(({ label, href, icon: ItemIcon, n }) => (
              <li key={label}>
                <a href={href}><ItemIcon size={16} aria-hidden />{label}
                  <span className="count">{n ?? "–"}</span></a>
              </li>
            ))}
          </ul>
          <p className="muted small foot-note">Version {health?.version ?? "–"}</p>
        </section>
      </div>
    </div>
  );
}
