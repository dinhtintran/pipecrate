import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { FileChange, Plan, Validation } from "../types";
import { Badge, ErrorBanner, IssueList, Spinner } from "./common";

const ACTION_TONE: Record<FileChange["action"], "ok" | "info" | "warn" | "error" | "neutral"> = {
  create: "ok", update: "info", delete: "warn", conflict: "error", keep: "warn",
  unchanged: "neutral", "user-owned": "neutral",
};

export function PlanView({ projectId, onGenerated }: {
  projectId: string; onGenerated: () => void;
}) {
  const [validation, setValidation] = useState<Validation | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [showUnchanged, setShowUnchanged] = useState(false);
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState<"plan" | "generate" | null>("plan");
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<string[] | null>(null);

  const refresh = useCallback(async () => {
    setBusy("plan");
    setError(null);
    try {
      const response = await api.plan(projectId);
      setValidation(response.validation);
      setPlan(response.plan);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }, [projectId]);

  useEffect(() => { refresh(); }, [refresh]);

  async function generate() {
    setBusy("generate");
    setError(null);
    try {
      const response = await api.generate(projectId, force);
      setResult(response.applied);
      setForce(false);
      onGenerated();
      await refresh();
    } catch (e) {
      setError(e);
      setBusy(null);
    }
  }

  const files = plan?.fileChanges.filter((f) => showUnchanged || f.action !== "unchanged") ?? [];
  const current = plan?.fileChanges.find((f) => f.path === selected);
  const pending = plan ? plan.fileChanges.filter((f) =>
    ["create", "update", "delete"].includes(f.action)).length : 0;

  return (
    <div className="page-body">
      <ErrorBanner error={error} onClose={() => setError(null)} />
      {busy === "plan" && !plan && <Spinner label="Computing plan…" />}
      {validation && !validation.ok && (
        <div className="banner banner-error">
          <strong>Fix these problems before generating.</strong>
          <IssueList issues={validation.issues} />
        </div>
      )}
      {result && (
        <div className="banner banner-ok">
          Generated {result.length} file change(s). Next: start the stack under
          <a href={`#/p/${encodeURIComponent(projectId)}/operate`}> Operate</a>.
        </div>
      )}
      {plan && (
        <>
          <section className="card">
            <div className="row between">
              <h3>Changes</h3>
              <div className="row">
                {Object.entries(plan.summary).map(([action, count]) => (
                  <Badge key={action} tone={ACTION_TONE[action as FileChange["action"]]}>
                    {count} {action}
                  </Badge>
                ))}
              </div>
            </div>
            <ul className="module-changes">
              {plan.moduleChanges.map((m) => (
                <li key={m.module}>
                  <Badge tone={m.change === "added" ? "ok" : m.change === "removed" ? "warn"
                    : m.change === "changed" ? "info" : "neutral"}>{m.change}</Badge>
                  <code>{m.module}</code>{!m.explicit && <span className="muted"> (implicit)</span>}
                </li>
              ))}
            </ul>
            {plan.conflicts.length > 0 && (
              <p className="warn-text small">
                {plan.conflicts.length} generated file(s) were edited by hand and will be kept.
                Tick “Overwrite edited files” to replace them.
              </p>
            )}
            <div className="actions">
              <button className="primary" onClick={generate}
                      disabled={busy !== null || (pending === 0 && !force)}>
                {busy === "generate" ? "Generating…" : pending ? `Generate (${pending} changes)`
                  : "Up to date"}
              </button>
              {plan.conflicts.length > 0 && (
                <label className="check">
                  <input type="checkbox" checked={force}
                         onChange={(e) => setForce(e.target.checked)} />
                  Overwrite edited files
                </label>
              )}
              <button onClick={refresh} disabled={busy !== null}>Refresh</button>
              <span className="muted small">Generating writes files only; nothing is started.</span>
            </div>
          </section>
          <section className="files">
            <div className="file-list card">
              <label className="check small">
                <input type="checkbox" checked={showUnchanged}
                       onChange={(e) => setShowUnchanged(e.target.checked)} />
                Show unchanged files
              </label>
              <ul>
                {files.map((f) => (
                  <li key={f.path}>
                    <button className={`file ${selected === f.path ? "active" : ""}`}
                            onClick={() => setSelected(f.path)}>
                      <Badge tone={ACTION_TONE[f.action]}>{f.action}</Badge>
                      <span className="path">{f.path}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
            <div className="file-preview card">
              {current?.content != null ? (
                <>
                  <div className="row between">
                    <code>{current.path}</code>
                    <span className="muted small">{current.ownership === "seed"
                      ? "Written once, then yours" : "Managed by PipeCrate"}</span>
                  </div>
                  <pre>{current.content}</pre>
                </>
              ) : <p className="muted">Select a file to preview its generated content.</p>}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
