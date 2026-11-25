import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { navigate } from "../nav";
import type { ModuleInfo, ProjectDetail, Spec } from "../types";
import { Badge, ErrorBanner, Spinner } from "./common";
import { ConfigForm } from "./ConfigForm";
import { ModulePicker } from "./ModulePicker";
import { Operate } from "./Operate";
import { PlanView } from "./PlanView";

const STEPS = [
  { id: "modules", label: "1. Modules" },
  { id: "configure", label: "2. Configure" },
  { id: "preview", label: "3. Preview & generate" },
  { id: "operate", label: "4. Operate" },
];

export function ProjectView({ projectId, step, modules, onChanged, onForgotten }: {
  projectId: string; step: string; modules: ModuleInfo[]; onChanged: () => void;
  onForgotten: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [confirmForget, setConfirmForget] = useState(false);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(
    () => api.project(projectId).then(setProject).catch(setError), [projectId]);
  useEffect(() => { load(); }, [load]);

  async function save(spec: Spec) {
    setBusy(true);
    setError(null);
    try {
      setProject(await api.saveSpec(projectId, spec));
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function toggleModule(id: string, enabled: boolean) {
    if (!project) return;
    const next: Spec = structuredClone(project.spec);
    const current = next.spec.modules[id] ?? {};
    if (enabled) next.spec.modules[id] = { ...current, enabled: true };
    else if (current.config) next.spec.modules[id] = { ...current, enabled: false };
    else delete next.spec.modules[id];  // nothing worth keeping
    save(next);
  }

  async function forget() {
    try {
      await api.forgetProject(projectId);
      onForgotten();
    } catch (e) {
      setError(e);
    }
  }

  if (!project) {
    if (!error) return <Spinner label="Loading project…" />;
    return (
      <div className="page narrow">
        <ErrorBanner error={error} />
        <p className="muted">The folder may have been moved or deleted. You can remove the
          project from the list (no files are deleted) and open it again from its new location.</p>
        <button onClick={forget}>Remove from list</button>
      </div>
    );
  }
  const { validation } = project;
  const errors = validation.issues.filter((i) => i.severity === "error").length;
  const warnings = validation.issues.filter((i) => i.severity === "warning").length;

  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1>{project.id}</h1>
          <div className="folder-line">
            <span aria-hidden>📁</span>
            <code title="Project folder">{project.path}</code>
            <button className="small-btn" onClick={() => {
              navigator.clipboard?.writeText(project.path).then(() => {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1500);
              });
            }}>{copied ? "Copied" : "Copy path"}</button>
            {!confirmForget ? (
              <button className="small-btn" onClick={() => setConfirmForget(true)}>
                Remove from list</button>
            ) : (
              <span className="row small">
                <span className="muted">Files stay on disk.</span>
                <button className="small-btn danger" onClick={forget}>Remove</button>
                <button className="small-btn" onClick={() => setConfirmForget(false)}>Cancel</button>
              </span>
            )}
          </div>
          <p className="muted">
            {project.spec.metadata.description || "No description"} · target{" "}
            <code>{project.spec.spec.deployment.target}</code> ·{" "}
            {project.generated ? "generated" : "not generated yet"}
          </p>
        </div>
        <div className="row">
          {errors > 0 ? <Badge tone="error">{errors} error{errors > 1 ? "s" : ""}</Badge>
            : <Badge tone="ok">valid</Badge>}
          {warnings > 0 && <Badge tone="warn">{warnings} warning{warnings > 1 ? "s" : ""}</Badge>}
        </div>
      </header>
      <nav className="steps" aria-label="Project steps">
        {STEPS.map((s) => (
          <button key={s.id} className={`step ${step === s.id ? "active" : ""}`}
                  onClick={() => navigate(projectId, s.id)}>{s.label}</button>
        ))}
      </nav>
      <ErrorBanner error={error} onClose={() => setError(null)} />
      {step === "modules" && (
        <ModulePicker project={project} modules={modules} busy={busy} onToggle={toggleModule} />
      )}
      {step === "configure" && (
        <ConfigForm key={JSON.stringify(project.spec)} project={project} modules={modules}
                    busy={busy} onSave={save} />
      )}
      {step === "preview" && (
        <PlanView projectId={projectId} onGenerated={() => { load(); onChanged(); }} />
      )}
      {step === "operate" && <Operate projectId={projectId} generated={project.generated} />}
    </div>
  );
}
