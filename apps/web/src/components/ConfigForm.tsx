import { useState } from "react";
import type { JsonSchema, ModuleInfo, ProjectDetail, Spec } from "../types";
import { IssueList } from "./common";

export type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);

export function deepMerge(base: Obj, over: Obj): Obj {
  const out: Obj = { ...base };
  for (const [k, v] of Object.entries(over)) {
    out[k] = isObj(v) && isObj(base[k]) ? deepMerge(base[k] as Obj, v) : v;
  }
  return out;
}

// Keep pipecrate.yaml minimal: store only values that differ from module defaults.
export function diff(value: Obj, defaults: Obj): Obj {
  const out: Obj = {};
  for (const [k, v] of Object.entries(value)) {
    if (isObj(v) && isObj(defaults[k])) {
      const nested = diff(v, defaults[k] as Obj);
      if (Object.keys(nested).length) out[k] = nested;
    } else if (JSON.stringify(v) !== JSON.stringify(defaults[k]) && v !== "") {
      out[k] = v;
    }
  }
  return out;
}

export function setIn(obj: Obj, path: string[], value: unknown): Obj {
  const [head, ...rest] = path;
  if (rest.length === 0) return { ...obj, [head]: value };
  return { ...obj, [head]: setIn(isObj(obj[head]) ? (obj[head] as Obj) : {}, rest, value) };
}

function Field({ name, schema, value, path, required, onChange }: {
  name: string; schema: JsonSchema; value: unknown; path: string[]; required: boolean;
  onChange: (path: string[], value: unknown) => void;
}) {
  const id = `f-${path.join("-")}`;
  const label = <span>{name}{required && <span className="req" title="required">*</span>}</span>;
  if (schema.type === "object" && schema.properties) {
    return (
      <fieldset className="nested">
        <legend>{name}</legend>
        {Object.entries(schema.properties).map(([key, child]) => (
          <Field key={key} name={key} schema={child} path={[...path, key]}
                 value={isObj(value) ? value[key] : undefined}
                 required={schema.required?.includes(key) ?? false} onChange={onChange} />
        ))}
      </fieldset>
    );
  }
  const help = schema.description && <small className="muted">{schema.description}</small>;
  if (schema.type === "boolean") {
    return (
      <label className="check" htmlFor={id}>
        <input id={id} type="checkbox" checked={value === true}
               onChange={(e) => onChange(path, e.target.checked)} />
        {label}{help}
      </label>
    );
  }
  if (schema.enum) {
    return (
      <label htmlFor={id}>{label}
        <select id={id} value={String(value ?? "")}
                onChange={(e) => onChange(path, e.target.value)}>
          {schema.enum.map((o) => <option key={String(o)}>{String(o)}</option>)}
        </select>{help}
      </label>
    );
  }
  if (schema.type === "array") {
    return <ListInput id={id} label={label} help={help} path={path} onChange={onChange}
                      value={Array.isArray(value) ? value.map(String) : []} />;
  }
  const numeric = schema.type === "integer" || schema.type === "number";
  return (
    <label htmlFor={id}>{label}
      <input id={id} type={numeric ? "number" : "text"} value={String(value ?? "")}
             min={schema.minimum} max={schema.maximum}
             onChange={(e) => onChange(path, numeric
               ? (e.target.value === "" ? undefined : Number(e.target.value))
               : e.target.value)} />
      {help}
    </label>
  );
}

// Lists of strings (buckets, databases) are edited as comma-separated text. The raw text is
// kept while typing so a trailing comma or space is not swallowed.
function ListInput({ id, label, help, path, value, onChange }: {
  id: string; label: React.ReactNode; help: React.ReactNode; path: string[]; value: string[];
  onChange: (path: string[], value: unknown) => void;
}) {
  const [text, setText] = useState(value.join(", "));
  return (
    <label htmlFor={id}>{label}
      <input id={id} value={text} placeholder="comma-separated"
             onChange={(e) => {
               setText(e.target.value);
               onChange(path, e.target.value.split(",").map((s) => s.trim()).filter(Boolean));
             }} />
      {help}
    </label>
  );
}

/** Schema-driven inputs for one module's config (full value, defaults merged in). */
export function ModuleFields({ module, value, onChange }: {
  module: ModuleInfo; value: Obj; onChange: (value: Obj) => void;
}) {
  const props = module.schema?.properties;
  if (!props) return <p className="muted">No settings.</p>;
  return (
    <>
      {Object.entries(props).map(([key, child]) => (
        <Field key={key} name={key} schema={child} path={[key]} value={value[key]}
               required={module.schema?.required?.includes(key) ?? false}
               onChange={(path, v) => onChange(setIn(value, path, v))} />
      ))}
    </>
  );
}

export function ConfigForm({ project, modules, busy, onSave }: {
  project: ProjectDetail; modules: ModuleInfo[]; busy: boolean; onSave: (spec: Spec) => void;
}) {
  const spec = project.spec;
  const enabled = modules.filter((m) => spec.spec.modules[m.id]?.enabled);
  const initial = Object.fromEntries(enabled.map((m) => [
    m.id, deepMerge(m.defaults, spec.spec.modules[m.id]?.config ?? {})]));
  const [values, setValues] = useState<Record<string, Obj>>(initial);
  const [deployment, setDeployment] = useState(spec.spec.deployment);
  const dirty = JSON.stringify(values) !== JSON.stringify(initial)
    || JSON.stringify(deployment) !== JSON.stringify(spec.spec.deployment);

  function save() {
    const next: Spec = structuredClone(spec);
    next.spec.deployment = deployment;
    for (const m of enabled) {
      const config = diff(values[m.id], m.defaults);
      const selection = { ...next.spec.modules[m.id] };
      if (Object.keys(config).length) selection.config = config;
      else delete selection.config;
      next.spec.modules[m.id] = selection;
    }
    onSave(next);
  }

  const configIssues = project.validation.issues.filter((i) =>
    ["invalid_config", "plaintext_secret", "port_conflict"].includes(i.code));

  return (
    <div className="page-body">
      <IssueList issues={configIssues} />
      <section className="card form">
        <h3>Deployment</h3>
        <label>Environment
          <select value={deployment.environment}
                  onChange={(e) => setDeployment({ ...deployment, environment: e.target.value })}>
            <option>dev</option><option>staging</option><option>prod</option>
          </select>
        </label>
        <label>Bind address
          <input value={deployment.bindAddress}
                 onChange={(e) => setDeployment({ ...deployment, bindAddress: e.target.value })} />
          <small className={deployment.bindAddress === "127.0.0.1" ? "muted" : "warn-text"}>
            Published ports listen on this address. Keep 127.0.0.1 unless you have secured the
            services; Trino and MinIO have no TLS in dev.
          </small>
        </label>
      </section>
      {enabled.length === 0 && <p className="muted">Enable modules first.</p>}
      {enabled.map((m) => (
        <section key={m.id} className="card form">
          <h3>{m.displayName}</h3>
          <ModuleFields module={m} value={values[m.id] ?? {}}
                        onChange={(v) => setValues((all) => ({ ...all, [m.id]: v }))} />
          {m.secrets.length > 0 && (
            <p className="small muted">
              Secrets ({m.secrets.join(", ")}) never go in pipecrate.yaml. They are generated into
              a local <code>.env</code> file.
            </p>
          )}
        </section>
      ))}
      <div className="actions sticky-bottom">
        <button className="primary" disabled={!dirty || busy} onClick={save}>
          {busy ? "Saving…" : "Save configuration"}
        </button>
        {dirty && <span className="muted small">Unsaved changes</span>}
      </div>
    </div>
  );
}
