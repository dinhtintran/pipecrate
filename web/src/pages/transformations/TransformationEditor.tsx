import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import {
  api, ApiError, type ConnectionInfo, message, type Schedule, type SqlResult, type TransformMode,
} from "../../api";
import { go } from "../../components";
import { ScheduleField } from "../connections/ScheduleField";
import { ResultGrid } from "../sql/ResultGrid";

const MODES: { id: TransformMode; label: string; help: string }[] = [
  { id: "overwrite", label: "Replace the table", help: "Each run rebuilds it from the query. Readers keep seeing the old table until the new one is ready." },
  { id: "append", label: "Add to the table", help: "Each run adds the rows the query returns. Use it when the query only selects new data." },
  { id: "merge", label: "Update by key", help: "New rows are added; rows with a key that already exists are replaced. The query must return one row per key." },
];

const STARTER = "-- Name tables with their schema, for example raw.orders.\nSELECT 1 AS id";

function slug(name: string): string {
  const s = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return /^[a-z]/.test(s) ? s : "";
}

const keysOf = (text: string) => [...new Set(text.split(/[\s,]+/).filter(Boolean))];

export function TransformationEditor({ id }: { id?: number }) {
  const [name, setName] = useState("");
  const [sql, setSql] = useState(id ? "" : STARTER);
  const [schema, setSchema] = useState("mart");
  const [table, setTable] = useState("");
  const [tableTouched, setTableTouched] = useState(!!id);
  const [mode, setMode] = useState<TransformMode>("overwrite");
  const [keysText, setKeysText] = useState("");
  const [schedule, setSchedule] = useState<Schedule | null>(id ? null : { kind: "manual" });
  const [afterId, setAfterId] = useState<number | null>(null);
  const [connections, setConnections] = useState<ConnectionInfo[]>([]);
  const [preview, setPreview] = useState<SqlResult | null>(null);
  const [previewError, setPreviewError] = useState<{ text: string; line?: number } | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const editor = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    api.connections().then(setConnections).catch(() => undefined);
    if (!id) return;
    api.transformation(id).then((t) => {
      setName(t.name);
      setSql(t.sql);
      setSchema(t.schema);
      setTable(t.table);
      setMode(t.mode);
      setKeysText(t.keys.join(", "));
      setSchedule(t.schedule);
      setAfterId(t.afterConnection?.id ?? null);
    }).catch((e) => setError(message(e)));
  }, [id]);

  const keys = keysOf(keysText);
  const columns = preview?.columns.map((c) => c.name) ?? [];
  const ready = name.trim() && sql.trim() && schema && table && (mode !== "merge" || keys.length);

  function toggleKey(column: string) {
    setKeysText((keys.includes(column) ? keys.filter((k) => k !== column) : [...keys, column])
      .join(", "));
  }

  async function runPreview() {
    const el = editor.current;
    const selected = el && el.selectionStart !== el.selectionEnd
      ? sql.slice(el.selectionStart, el.selectionEnd) : "";
    setPreviewing(true);
    setPreviewError(null);
    try {
      setPreview(await api.runSql(selected || sql, null, 100));
    } catch (e) {
      setPreview(null);
      const line = e instanceof ApiError ? e.detail.line : undefined;
      setPreviewError({ text: message(e), line: typeof line === "number" ? line : undefined });
    } finally {
      setPreviewing(false);
    }
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runPreview();
    } else if (event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      const el = event.currentTarget;
      const start = el.selectionStart;
      setSql(sql.slice(0, start) + "  " + sql.slice(el.selectionEnd));
      requestAnimationFrame(() => el.setSelectionRange(start + 2, start + 2));
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!schedule) return;
    setBusy(true);
    setError("");
    setFieldErrors({});
    const body = { name, sql, schema, table, mode, keys: mode === "merge" ? keys : [],
                   schedule, afterConnectionId: afterId };
    try {
      const saved = id ? await api.updateTransformation(id, body)
        : await api.createTransformation(body);
      go(`#/transformations/${saved.id}`);
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError) setFieldErrors(e.fields);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page wide">
      <header className="page-head">
        <a href={id ? `#/transformations/${id}` : "#/transformations"} className="back">
          ← {id ? "Transformation" : "Transformations"}</a>
        <h1>{id ? "Edit transformation" : "New transformation"}</h1>
        <p className="muted">Write a query over your loaded tables. Its result is saved as a new
          table that you can query, use in notebooks and share.</p>
      </header>
      <form className="stack" onSubmit={save} noValidate>
        {error && <div className="banner error" role="alert">{error}</div>}

        <section className="card form">
          <label>
            <span>Name</span>
            <input value={name} maxLength={64} required placeholder="Daily sales"
                   onChange={(e) => {
                     setName(e.target.value);
                     if (!tableTouched) setTable(slug(e.target.value));
                   }} />
            {fieldErrors.name && <span className="field-error">{fieldErrors.name}</span>}
          </label>
          <div className="sql-editor">
            <span className="label-text">Query</span>
            <textarea ref={editor} value={sql} spellCheck={false} aria-label="SQL query"
                      onChange={(e) => setSql(e.target.value)} onKeyDown={onKey} />
            <div className="row between wrap">
              <span className="muted small">Preview shows the first 100 rows and changes nothing.
                Ctrl+Enter (⌘+Enter) previews.</span>
              <button type="button" disabled={previewing || !sql.trim()} onClick={runPreview}>
                {previewing ? "Running…" : "Preview"}</button>
            </div>
            {fieldErrors.sql && <span className="field-error">{fieldErrors.sql}</span>}
          </div>
          {previewError && (
            <div className="banner error" role="alert">
              {previewError.text}
            </div>
          )}
          {preview && (
            <div className="card flush">
              <div className="table-tools">
                <span className="small">
                  {preview.rowCount.toLocaleString()} row{preview.rowCount === 1 ? "" : "s"}
                  {preview.truncated && " (first 100 shown)"} · {preview.columns.length} columns
                </span>
              </div>
              <ResultGrid result={preview} />
            </div>
          )}
        </section>

        <section className="card form">
          <h3>Result table</h3>
          <div className="fields">
            <label>
              <span>Schema</span>
              <input value={schema} maxLength={63} required className="mono"
                     onChange={(e) => setSchema(e.target.value.toLowerCase())} />
              <span className="muted small">Not the schema that connections load into. Created if missing.</span>
              {fieldErrors.schema && <span className="field-error">{fieldErrors.schema}</span>}
            </label>
            <label>
              <span>Table</span>
              <input value={table} maxLength={63} required placeholder="daily_sales" className="mono"
                     onChange={(e) => { setTable(e.target.value.toLowerCase()); setTableTouched(true); }} />
              <span className="muted small">Lowercase letters, digits and _.</span>
              {fieldErrors.table && <span className="field-error">{fieldErrors.table}</span>}
            </label>
          </div>
          <fieldset className="choice three">
            <legend>How each run writes it</legend>
            {MODES.map((m) => (
              <label key={m.id} className={`choice-opt ${mode === m.id ? "on" : ""}`}>
                <input type="radio" name="mode" checked={mode === m.id}
                       onChange={() => setMode(m.id)} />
                <span><strong>{m.label}</strong><span className="muted small block">{m.help}</span></span>
              </label>
            ))}
          </fieldset>
          {mode === "merge" && (
            <label>
              <span>Key column(s)</span>
              <input value={keysText} className="mono" placeholder="id"
                     onChange={(e) => setKeysText(e.target.value.toLowerCase())} />
              {columns.length > 0 && (
                <span className="row wrap">
                  {columns.map((c) => (
                    <button type="button" key={c} aria-pressed={keys.includes(c)}
                            className={`day ${keys.includes(c) ? "on" : ""}`}
                            onClick={() => toggleKey(c)}>{c}</button>
                  ))}
                </span>
              )}
              <span className="muted small">
                Separate several columns with commas.
                {columns.length === 0 && " Preview the query to pick from its columns."}
              </span>
              {fieldErrors.keys && <span className="field-error">{fieldErrors.keys}</span>}
            </label>
          )}
        </section>

        <section className="card form">
          {schedule && <ScheduleField value={schedule} onChange={setSchedule}
                                      error={fieldErrors.schedule} />}
          <label>
            <span>Also run after a connection</span>
            <select value={afterId ?? ""} onChange={(e) => setAfterId(Number(e.target.value) || null)}>
              <option value="">(no)</option>
              {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <span className="muted small">Runs every time that connection finishes loading
              successfully, so the result follows fresh data.</span>
            {fieldErrors.afterConnectionId && (
              <span className="field-error">{fieldErrors.afterConnectionId}</span>
            )}
          </label>
        </section>

        <div className="row between">
          <span className="small error-text">
            {mode === "merge" && keys.length === 0 && "Choose the key column(s)."}
          </span>
          <button className="primary" disabled={busy || !ready}>
            {busy ? "Saving…" : id ? "Save changes" : "Create transformation"}
          </button>
        </div>
      </form>
    </div>
  );
}
