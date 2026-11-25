import type { ModuleInfo, ProjectDetail } from "../types";
import { Badge, IssueList, maturityTone } from "./common";

const CATEGORY_ORDER = ["ingestion", "storage", "processing", "orchestration", "serving",
  "observability", "infrastructure"];

export function ModulePicker({ project, modules, busy, onToggle }: {
  project: ProjectDetail; modules: ModuleInfo[]; busy: boolean;
  onToggle: (id: string, enabled: boolean) => void;
}) {
  const selections = project.spec.spec.modules;
  const validation = project.validation;
  const implicit = new Map(validation.modules.filter((m) => !m.explicit).map((m) => [m.id, m]));
  const categories = CATEGORY_ORDER.filter((c) => modules.some((m) => m.category === c));

  return (
    <div className="two-col">
      <section>
        {categories.map((category) => (
          <div key={category} className="category">
            <h3 className="section-label">{category}</h3>
            <div className="module-grid">
              {modules.filter((m) => m.category === category).map((m) => {
                const enabled = selections[m.id]?.enabled ?? false;
                const auto = implicit.get(m.id);
                return (
                  <article key={m.id} className={`module-card ${enabled ? "on" : ""}`}>
                    <header>
                      <div>
                        <h4>{m.displayName}</h4>
                        <span className="muted small">{m.version} · {m.runtimeKind}</span>
                      </div>
                      <label className="switch" title={enabled ? "Disable" : "Enable"}>
                        <input type="checkbox" checked={enabled} disabled={busy}
                               onChange={(e) => onToggle(m.id, e.target.checked)} />
                        <span aria-hidden />
                        <span className="sr-only">Enable {m.displayName}</span>
                      </label>
                    </header>
                    <p className="small">{m.description}</p>
                    <div className="tags">
                      <Badge tone={maturityTone(m.maturity)}>{m.maturity}</Badge>
                      {auto && <Badge tone="info">added automatically</Badge>}
                      {m.memoryMb != null && <Badge>~{m.memoryMb} MB</Badge>}
                    </div>
                    {m.provides.length > 0 && (
                      <p className="small muted">Provides: {m.provides.join(", ")}</p>
                    )}
                    {m.dependencies.length > 0 && (
                      <p className="small muted">
                        Needs: {m.dependencies.map((d) =>
                          d.capability + (d.when ? " (when configured)" : "")).join(", ")}
                      </p>
                    )}
                    {m.maturity !== "stable" && m.maturityNote && (
                      <p className="small warn-text">{m.maturityNote}</p>
                    )}
                  </article>
                );
              })}
            </div>
          </div>
        ))}
        <p className="muted small">
          Only modules that actually work are listed. Spark, dbt, Airflow, Airbyte and the Iceberg
          catalog are on the roadmap.
        </p>
      </section>
      <aside className="card sticky">
        <h3>Resolved stack</h3>
        {validation.modules.length === 0 && <p className="muted">No modules selected.</p>}
        <ul className="resolved">
          {validation.order.map((id) => {
            const m = validation.modules.find((x) => x.id === id)!;
            return (
              <li key={id}>
                <strong>{m.displayName}</strong>
                <span className="muted small">{m.runtimeKind} · {m.mode}</span>
                {!m.explicit && <div className="small info-text">{m.reason}</div>}
              </li>
            );
          })}
        </ul>
        {validation.edges.length > 0 && (
          <>
            <h4>Dependencies</h4>
            <ul className="edges small">
              {validation.edges.map((e, i) => (
                <li key={i}><code>{e.consumer}</code> → <code>{e.provider}</code>
                  <span className="muted"> ({e.capability})</span></li>
              ))}
            </ul>
          </>
        )}
        {validation.memoryMb > 0 && (
          <p className="small">Estimated memory: <strong>
            ~{(validation.memoryMb / 1024).toFixed(1)} GB</strong> <span className="muted">
            (rough)</span></p>
        )}
        <h4>Checks</h4>
        <IssueList issues={validation.issues} empty="No problems found." />
      </aside>
    </div>
  );
}
