import { useState } from "react";
import { api } from "../../api";
import type { Issue, ModuleInfo, Spec } from "../../types";
import { ErrorBanner, IssueList, Spinner } from "../common";
import { diff } from "../ConfigForm";
import { INDUSTRIES, WAREHOUSES } from "./catalog";
import { type Draft, draftModules, moduleValue, targetFolder } from "./draft";

type Result =
  | { kind: "generated"; id: string; files: number }
  | { kind: "saved"; id: string; issues: Issue[] };

export function ReviewStep({ draft, modules, onEdit, onOpen, onBack, onCreated }: {
  draft: Draft; modules: ModuleInfo[]; onEdit: (step: number) => void;
  onOpen: (id: string, step: string) => void; onBack: () => void;
  onCreated: () => void;  // called once the project exists, and again when it is generated
}) {
  const [generate, setGenerate] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<Result | null>(null);
  const enabled = draftModules(draft, modules);
  const warehouse = WAREHOUSES.find((w) => w.id === draft.warehouse);
  const industry = INDUSTRIES.find((i) => i.id === draft.industry);
  const changed = enabled.filter((m) => Object.keys(diff(moduleValue(draft, m), m.defaults)).length);

  async function create() {
    setError(null);
    let id = "";
    try {
      setBusy("Creating project…");
      const created = await api.createProject({
        name: draft.name, path: targetFolder(draft), description: draft.description,
        modules: enabled.map((m) => m.id), adoptExisting: draft.adopt });
      id = created.id;
      onCreated();
      const spec: Spec = structuredClone(created.spec);
      if (draft.industry) spec.metadata.industry = draft.industry;
      spec.spec.deployment.environment = draft.environment;
      for (const m of enabled) {
        const config = diff(moduleValue(draft, m), m.defaults);
        if (Object.keys(config).length) spec.spec.modules[m.id] = { ...spec.spec.modules[m.id], config };
      }
      const saved = await api.saveSpec(id, spec);
      if (!generate || !saved.validation.ok) {
        setResult({ kind: "saved", id, issues: saved.validation.issues });
        return;
      }
      setBusy("Generating files…");
      const out = await api.generate(id, false);
      setResult({ kind: "generated", id, files: out.applied.length });
      onCreated();
    } catch (e) {
      setError(e);
      if (id) setResult({ kind: "saved", id, issues: [] });
    } finally {
      setBusy("");
    }
  }

  if (result) {
    return (
      <div className="finish">
        <div className="finish-mark" aria-hidden>✓</div>
        <h2>{result.kind === "generated" ? "Your project is ready" : "Project created"}</h2>
        <p className="muted">
          <code>{targetFolder(draft)}</code>
          {result.kind === "generated" && <> now holds {result.files} generated files.</>}
        </p>
        <ErrorBanner error={error} />
        {result.kind === "saved" && <IssueList issues={result.issues} />}
        <div className="row center">
          {result.kind === "generated" ? (
            <button className="primary" onClick={() => onOpen(result.id, "operate")}>
              Start the platform
            </button>
          ) : (
            <button className="primary" onClick={() => onOpen(result.id, "configure")}>
              Open project
            </button>
          )}
          <button onClick={() => onOpen(result.id, "preview")}>Browse files</button>
        </div>
      </div>
    );
  }

  return (
    <div className="stack">
      <ErrorBanner error={error} onClose={() => setError(null)} />
      <dl className="summary">
        <Row label="Workspace" step={0} onEdit={onEdit}>
          <strong>{draft.name}</strong> <code>{targetFolder(draft)}</code>
          {draft.description && <div className="muted small">{draft.description}</div>}
        </Row>
        <Row label="Industry" step={1} onEdit={onEdit}>
          {industry?.title ?? <span className="muted">Skipped</span>}
        </Row>
        <Row label="Warehouse" step={2} onEdit={onEdit}>
          {warehouse ? <>{warehouse.title} <span className="muted">{warehouse.subtitle}</span></>
            : <span className="muted">None</span>}
        </Row>
        <Row label="Data sources" step={3} onEdit={onEdit}>
          {draft.sources.length ? draft.sources.join(", ")
            : <span className="muted">None yet: add them later</span>}
        </Row>
        <Row label="Configuration" step={4} onEdit={onEdit}>
          {draft.environment} environment;{" "}
          {changed.length ? `custom settings for ${changed.map((m) => m.displayName).join(", ")}`
            : "default settings"}
        </Row>
        <Row label="Services">
          {enabled.map((m) => `${m.displayName} ${m.version}`).join(" · ") || "—"}
        </Row>
      </dl>
      <label className="check">
        <input type="checkbox" checked={generate} onChange={(e) => setGenerate(e.target.checked)} />
        Generate the project files now (Compose file, scripts, docs). Nothing is started yet.
      </label>
      <footer className="wizard-foot">
        <button disabled={!!busy} onClick={onBack}>Back</button>
        <span className="grow" />
        {busy ? <Spinner label={busy} /> : (
          <button className="primary" onClick={create}>Create project</button>
        )}
      </footer>
    </div>
  );
}

function Row({ label, step, onEdit, children }: {
  label: string; step?: number; onEdit?: (step: number) => void; children: React.ReactNode;
}) {
  return (
    <div className="summary-row">
      <dt>{label}</dt>
      <dd>{children}</dd>
      {step !== undefined && onEdit && (
        <button className="link small" onClick={() => onEdit(step)}>Edit</button>
      )}
    </div>
  );
}
