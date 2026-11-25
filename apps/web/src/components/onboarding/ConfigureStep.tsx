import type { ModuleInfo } from "../../types";
import { Badge } from "../common";
import { ModuleFields } from "../ConfigForm";
import { type Draft, draftModules, moduleValue } from "./draft";

export function ConfigureStep({ draft, modules, update }: {
  draft: Draft; modules: ModuleInfo[]; update: (patch: Partial<Draft>) => void;
}) {
  const enabled = draftModules(draft, modules);
  const memory = enabled.reduce((sum, m) => sum + (m.memoryMb ?? 0), 0);
  return (
    <div className="form">
      <div className="grid-2">
        <label>
          <span>Environment</span>
          <select value={draft.environment}
                  onChange={(e) => update({ environment: e.target.value as Draft["environment"] })}>
            <option value="dev">dev</option>
            <option value="staging">staging</option>
            <option value="prod">prod</option>
          </select>
        </label>
        <div className="stat">
          <span className="muted small">Estimated memory</span>
          <strong>{memory >= 1024 ? `${(memory / 1024).toFixed(1)} GB` : `${memory} MB`}</strong>
          <span className="muted small">for {enabled.length} services in Docker</span>
        </div>
      </div>
      <p className="muted small">
        The defaults work as they are. Change a port only if something else on this machine
        already uses it.
      </p>
      {enabled.map((m, i) => (
        <details key={m.id} className="card module-config" open={i === 0}>
          <summary>
            <strong>{m.displayName}</strong>
            <span className="muted small">{m.description}</span>
            <Badge>{m.version}</Badge>
          </summary>
          <div className="form">
            <ModuleFields module={m} value={moduleValue(draft, m)}
                          onChange={(v) => update({ config: { ...draft.config, [m.id]: v } })} />
            {m.secrets.length > 0 && (
              <p className="small muted">
                Credentials ({m.secrets.join(", ")}) are generated into a local <code>.env</code>
                {" "}file and never written to pipecrate.yaml.
              </p>
            )}
          </div>
        </details>
      ))}
    </div>
  );
}
