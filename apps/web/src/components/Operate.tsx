import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { ServiceStatus } from "../types";
import { Badge, ErrorBanner, Spinner } from "./common";

const APP_MODULE = "pipecrate-runtime";

/** Browser URL of the PipeCrate app, from a Compose port mapping like "127.0.0.1:8070->8000". */
function appUrl(status: ServiceStatus[] | null): string | null {
  const app = status?.find((s) => s.module === APP_MODULE && s.state === "running"
    && (s.health === "" || s.health === "healthy"));
  const match = app?.ports.match(/^(.*):(\d+)->8000/);
  if (!match) return null;
  const host = ["0.0.0.0", "::", "[::]", ""].includes(match[1]) ? "127.0.0.1" : match[1];
  return `http://${host}:${match[2]}`;
}

function stateTone(s: ServiceStatus) {
  if (s.state === "running") return s.health === "unhealthy" ? "error"
    : s.health === "starting" ? "warn" : "ok";
  if (s.state === "not-created") return "neutral";
  return s.state === "exited" && s.exit_code === 0 ? "neutral" : "error";
}

export function Operate({ projectId, generated }: { projectId: string; generated: boolean }) {
  const [status, setStatus] = useState<ServiceStatus[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [logsFor, setLogsFor] = useState<string | null>(null);
  const [logs, setLogs] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const [showDestroy, setShowDestroy] = useState(false);
  const [envAdded, setEnvAdded] = useState<string[]>([]);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.status(projectId));
    } catch (e) {
      setError(e);
    }
  }, [projectId]);

  useEffect(() => {
    if (!generated) return;
    refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [generated, refresh]);

  async function run(label: string, action: () => Promise<unknown>) {
    setBusy(label);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function showLogs(module: string) {
    setLogsFor(module);
    setLogs("");
    try {
      setLogs((await api.logs(projectId, module)).logs || "(no output yet)");
    } catch (e) {
      setError(e);
    }
  }

  if (!generated) {
    return (
      <div className="page-body">
        <div className="banner">
          This project has not been generated yet. Go to
          <a href={`#/p/${encodeURIComponent(projectId)}/preview`}> Preview & generate</a> first.
        </div>
      </div>
    );
  }

  const modules = [...new Set((status ?? []).map((s) => s.module))];
  const url = appUrl(status);
  const hasApp = modules.includes(APP_MODULE);

  return (
    <div className="page-body">
      <ErrorBanner error={error} onClose={() => setError(null)} />
      {envAdded.length > 0 && (
        <div className="banner">
          Added generated values to <code>.env</code> for: {envAdded.join(", ")}.
        </div>
      )}
      {hasApp && (
        <section className="card app-card">
          <div>
            <h3>PipeCrate App</h3>
            <p className="muted small">
              Manage sources, destinations and connections here. Sign in as <code>admin</code>;
              the first password is <code>PIPECRATE_ADMIN_PASSWORD</code> in this project's
              {" "}<code>.env</code>.
            </p>
          </div>
          {url ? (
            <a className="button primary" href={url} target="_blank" rel="noreferrer">
              Open the app ↗
            </a>
          ) : <span className="muted small">Start the platform to open it.</span>}
        </section>
      )}
      <section className="card">
        <div className="row between">
          <h3>Services</h3>
          <div className="row">
            {busy && <Spinner label={busy} />}
            <button className="primary" disabled={busy !== null}
                    onClick={() => run("Starting all services…", async () => {
                      setEnvAdded((await api.up(projectId)).envAdded ?? []);
                    })}>
              Start all
            </button>
            <button disabled={busy !== null}
                    onClick={() => run("Stopping…", () => api.down(projectId))}>
              Stop (keep data)
            </button>
          </div>
        </div>
        <p className="muted small">
          Starting waits until health checks pass. The first start downloads images and can take
          a few minutes.
        </p>
        <table className="table">
          <thead>
            <tr><th>Module</th><th>Service</th><th>State</th><th>Ports</th><th /></tr>
          </thead>
          <tbody>
            {(status ?? []).map((s) => (
              <tr key={s.service}>
                <td><code>{s.module}</code></td>
                <td>{s.service}</td>
                <td><Badge tone={stateTone(s)}>{s.state}{s.health ? ` · ${s.health}` : ""}</Badge></td>
                <td className="small">{s.ports || <span className="muted">-</span>}</td>
                <td className="row end">
                  <button className="small-btn" disabled={busy !== null}
                          onClick={() => run(`Deploying ${s.module}…`, async () => {
                            setEnvAdded((await api.up(projectId, [s.module])).envAdded ?? []);
                          })}>
                    {s.state === "running" ? "Redeploy" : "Start"}
                  </button>
                  <button className="small-btn" onClick={() => showLogs(s.module)}>Logs</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {status === null && <Spinner label="Reading status…" />}
      </section>

      {logsFor && (
        <section className="card">
          <div className="row between">
            <h3>Logs: {logsFor}</h3>
            <div className="row">
              <button className="small-btn" onClick={() => showLogs(logsFor)}>Reload</button>
              <button className="small-btn" onClick={() => setLogsFor(null)}>Close</button>
            </div>
          </div>
          <p className="muted small">Last 300 lines. Known secrets from .env are masked.</p>
          <pre className="logs">{logs || "Loading…"}</pre>
        </section>
      )}

      <section className="card danger-zone">
        <div className="row between">
          <div>
            <h3>Delete data</h3>
            <p className="muted small">
              Stops everything and permanently deletes this project's volumes
              {modules.length ? ` (${modules.join(", ")})` : ""}.
            </p>
          </div>
          {!showDestroy && <button className="danger" onClick={() => setShowDestroy(true)}>
            Delete volumes…</button>}
        </div>
        {showDestroy && (
          <div className="row">
            <input placeholder={`Type ${projectId} to confirm`} value={confirmText}
                   onChange={(e) => setConfirmText(e.target.value)} />
            <button className="danger" disabled={confirmText !== projectId || busy !== null}
                    onClick={() => run("Deleting…", async () => {
                      await api.down(projectId, true, confirmText);
                      setShowDestroy(false);
                      setConfirmText("");
                    })}>
              Delete permanently
            </button>
            <button onClick={() => { setShowDestroy(false); setConfirmText(""); }}>Cancel</button>
          </div>
        )}
      </section>
    </div>
  );
}
