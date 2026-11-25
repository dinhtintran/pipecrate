import { useEffect, useState } from "react";
import {
  api, type ConnectionInfo, type Connector, connectorApi, type Health, message, type RunInfo,
  type User,
} from "../api";
import { RunsTable } from "./runs/RunPages";

interface Counts {
  sources: Connector[];
  destinations: Connector[];
  connections: ConnectionInfo[];
  runs: RunInfo[];
}

export function Overview({ user }: { user: User }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [data, setData] = useState<Counts | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(message(e)));
    Promise.all([connectorApi("sources").list(), connectorApi("destinations").list(),
                 api.connections(), api.runs(undefined, 5)])
      .then(([sources, destinations, connections, runs]) =>
        setData({ sources, destinations, connections, runs }))
      .catch((e) => setError(message(e)));
  }, []);

  const synced = !!data?.runs.some((r) => r.status === "succeeded");
  const steps = [
    { title: "Add a destination", text: "Choose the warehouse your data loads into.",
      done: !!data?.destinations.length, href: "#/destinations" },
    { title: "Add a source", text: "Connect a database such as PostgreSQL or MySQL.",
      done: !!data?.sources.length, href: "#/sources" },
    { title: "Create a connection", text: "Pick tables and how each one syncs.",
      done: !!data?.connections.length, href: "#/connections" },
    { title: "Run the first sync", text: "Open the connection and press Run now.",
      done: synced, href: "#/connections" },
  ];
  const next = steps.find((s) => !s.done);

  return (
    <div className="page">
      <header className="page-head">
        <h1>Welcome, {user.username}</h1>
        <p className="muted">{synced ? "Your data is flowing." : "Four steps to your first sync."}</p>
      </header>
      {error && <div className="banner error">{error}</div>}
      <div className="grid">
        <section className="card">
          <h3>Getting started</h3>
          <ol className="checklist">
            {steps.map((step, i) => (
              <li key={step.title}>
                <span className={`check-num${step.done ? " done" : ""}`} aria-hidden>
                  {step.done ? "✓" : i + 1}
                </span>
                <div>
                  <a href={step.href}><strong>{step.title}</strong></a>
                  {step === next && <span className="badge badge-info">Next</span>}
                  <div className="muted small">{step.text}</div>
                </div>
              </li>
            ))}
          </ol>
        </section>
        <section className="card">
          <h3>System</h3>
          <dl className="facts">
            <dt>Status</dt>
            <dd>{health ? (health.status === "ok"
              ? <span className="badge badge-ok">Healthy</span>
              : <span className="badge badge-error">Degraded</span>) : "…"}</dd>
            <dt>Sources</dt><dd>{data?.sources.length ?? "…"}</dd>
            <dt>Destinations</dt><dd>{data?.destinations.length ?? "…"}</dd>
            <dt>Connections</dt><dd>{data?.connections.length ?? "…"}</dd>
            <dt>Version</dt><dd>{health?.version ?? "…"}</dd>
          </dl>
        </section>
      </div>
      {data && data.runs.length > 0 && (
        <section className="card flush">
          <div className="table-tools"><h3>Recent runs</h3>
            <a href="#/runs" className="grow-right small">All runs</a></div>
          <RunsTable runs={data.runs} showConnection />
        </section>
      )}
    </div>
  );
}
