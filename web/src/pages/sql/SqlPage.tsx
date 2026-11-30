import { Play } from "@phosphor-icons/react";
import { type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  api, ApiError, message, type SavedQuery, type SqlResult, type SqlSchemaTree,
} from "../../api";
import { go } from "../../components";
import { downloadCsv, ResultGrid } from "./ResultGrid";
import { quoteIdent, SchemaTree } from "./SchemaTree";

const DRAFT_KEY = "pipecrate.sql.draft";
const STARTER = "-- Query the lakehouse. Press Ctrl+Enter (⌘+Enter) to run.\nSELECT 1";

function readDraft(): string {
  try { return localStorage.getItem(DRAFT_KEY) ?? STARTER; } catch { return STARTER; }
}
function writeDraft(text: string) {
  try { localStorage.setItem(DRAFT_KEY, text); } catch { /* private mode: keep in memory */ }
}

interface SqlError { message: string; line?: number | null; column?: number | null }

export function SqlPage({ id }: { id?: number }) {
  const [tree, setTree] = useState<SqlSchemaTree | null>(null);
  const [treeError, setTreeError] = useState("");
  const [schema, setSchema] = useState<string | null>(null);
  const [text, setText] = useState(id ? "" : readDraft);
  const [saved, setSaved] = useState<SavedQuery | null>(null);
  const [queries, setQueries] = useState<SavedQuery[]>([]);
  const [result, setResult] = useState<SqlResult | null>(null);
  const [error, setError] = useState<SqlError | null>(null);
  const [running, setRunning] = useState(false);
  const [naming, setNaming] = useState<"" | "save" | "saveAs">("");
  const [name, setName] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const editor = useRef<HTMLTextAreaElement>(null);

  const loadTree = useCallback(() => {
    setTreeError("");
    api.sqlSchema().then((t) => {
      setTree(t);
      setSchema((current) => current ?? (t.schemas.find((s) => s.name === "raw")?.name
        ?? t.schemas[0]?.name ?? null));
    }).catch((e) => setTreeError(message(e)));
  }, []);
  useEffect(loadTree, [loadTree]);
  useEffect(() => { api.queries().then(setQueries).catch(() => undefined); }, []);
  useEffect(() => {
    if (!id) return;
    api.query(id).then((q) => {
      setSaved(q);
      setText(q.sql);
      if (q.schema) setSchema(q.schema);
    }).catch((e) => setError({ message: message(e) }));
  }, [id]);

  const dirty = saved ? saved.sql !== text || (saved.schema ?? null) !== schema : false;
  function edit(value: string) {
    setText(value);
    if (!saved) writeDraft(value);
  }

  async function run(sqlText?: string) {
    const el = editor.current;
    const selected = el && el.selectionStart !== el.selectionEnd
      ? text.slice(el.selectionStart, el.selectionEnd) : "";
    const statement = sqlText ?? (selected || text);
    setRunning(true);
    setError(null);
    setNotice("");
    try {
      setResult(await api.runSql(statement, schema));
    } catch (e) {
      setResult(null);
      const detail = e instanceof ApiError ? e.detail : {};
      setError({ message: message(e), line: detail.line as number | null,
                 column: detail.column as number | null });
      if (!sqlText && !selected && typeof detail.line === "number") {
        focusAt(detail.line, (detail.column as number) ?? 1);
      }
    } finally {
      setRunning(false);
    }
  }

  function focusAt(line: number, column: number) {
    const el = editor.current;
    if (!el) return;
    const lines = text.split("\n");
    const offset = lines.slice(0, line - 1).reduce((n, l) => n + l.length + 1, 0) + column - 1;
    el.focus();
    el.setSelectionRange(offset, Math.min(offset + 1, text.length));
  }

  function insert(snippet: string) {
    const el = editor.current;
    const start = el?.selectionStart ?? text.length;
    const end = el?.selectionEnd ?? text.length;
    edit(text.slice(0, start) + snippet + text.slice(end));
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(start + snippet.length, start + snippet.length);
    });
  }

  function preview(schemaName: string, table: string) {
    const statement = `SELECT *\nFROM ${quoteIdent(schemaName)}.${quoteIdent(table)}\nLIMIT 100`;
    edit(statement);
    run(statement);
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      run();
    } else if (event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      insert("  ");
    }
  }

  async function save(asNew: boolean) {
    setError(null);
    try {
      const body = { name: asNew || !saved ? name : saved.name, sql: text, schema };
      const result = saved && !asNew ? await api.updateQuery(saved.id, body)
        : await api.createQuery(body);
      setSaved(result);
      setNaming("");
      setQueries(await api.queries());
      setNotice(`Saved as "${result.name}".`);
      if (!saved || asNew) window.history.replaceState(null, "", `#/sql/${result.id}`);
    } catch (e) {
      setError({ message: message(e) });
    }
  }

  async function remove() {
    if (!saved) return;
    try {
      await api.deleteQuery(saved.id);
      setConfirmDelete(false);
      go("#/sql");
    } catch (e) {
      setError({ message: message(e) });
    }
  }

  return (
    <div className="page">
      <header className="page-head row between wrap">
        <div>
          <h1>{saved ? saved.name : "SQL"}{dirty && <span className="muted"> •</span>}</h1>
          <p className="muted">Query the lakehouse with SQL (Trino). The editor can read
            tables but not change them.</p>
        </div>
        <div className="row wrap">
          <select className="auto" aria-label="Saved queries" value={saved?.id ?? ""}
                  onChange={(e) => go(e.target.value ? `#/sql/${e.target.value}` : "#/sql")}>
            <option value="">{queries.length ? "Saved queries…" : "No saved queries"}</option>
            {queries.map((q) => <option key={q.id} value={q.id}>{q.name}</option>)}
          </select>
          {saved && <button onClick={() => go("#/sql")}>New query</button>}
        </div>
      </header>

      <div className="sql-layout">
        <SchemaTree tree={tree} error={treeError} onReload={loadTree}
                    onPreview={preview} onInsert={insert} />

        <section className="stack">
          <div className="card sql-editor">
            <textarea ref={editor} value={text} spellCheck={false} aria-label="SQL"
                      onChange={(e) => edit(e.target.value)} onKeyDown={onKey} />
            <div className="row between wrap sql-actions">
              <div className="row wrap">
                <button className="primary" disabled={running} onClick={() => run()}>
                  {running ? "Running…" : <><Play size={13} weight="fill" aria-hidden />Run</>}</button>
                <label className="inline">
                  <span className="muted small">Default schema</span>
                  <select className="auto" value={schema ?? ""}
                          onChange={(e) => setSchema(e.target.value || null)}>
                    <option value="">(none)</option>
                    {tree?.schemas.map((s) => <option key={s.name}>{s.name}</option>)}
                  </select>
                </label>
              </div>
              <div className="row wrap">
                {saved && <button disabled={!dirty} onClick={() => save(false)}>Save</button>}
                <button onClick={() => { setName(saved ? `${saved.name} (copy)` : "");
                                         setNaming(saved ? "saveAs" : "save"); }}>
                  {saved ? "Save as…" : "Save…"}</button>
                {saved && <button className="danger" onClick={() => setConfirmDelete(true)}>
                  Delete…</button>}
              </div>
            </div>
            {naming && (
              <form className="row wrap naming" onSubmit={(e) => { e.preventDefault(); save(true); }}>
                <input autoFocus value={name} maxLength={100} placeholder="Name of the query"
                       aria-label="Query name" onChange={(e) => setName(e.target.value)} />
                <button className="primary" disabled={!name.trim()}>Save</button>
                <button type="button" onClick={() => setNaming("")}>Cancel</button>
              </form>
            )}
            {confirmDelete && (
              <div className="banner warn row between wrap">
                <span>Delete the saved query "{saved?.name}"? This cannot be undone.</span>
                <span className="row">
                  <button onClick={() => setConfirmDelete(false)}>Keep it</button>
                  <button className="danger solid" onClick={remove}>Delete</button>
                </span>
              </div>
            )}
          </div>

          {notice && <div className="banner ok" role="status">{notice}</div>}
          {error && (
            <div className="banner error" role="alert">
              {error.message}
              {error.line ? <span className="small"> (line {error.line}, column {error.column})</span> : null}
            </div>
          )}

          {result && (
            <section className="card flush">
              <div className="table-tools">
                <span className="small">
                  {result.rowCount.toLocaleString()} row{result.rowCount === 1 ? "" : "s"}
                  {result.truncated && " (first rows only; add a LIMIT or filter to see the rest)"}
                  {" "}· {(result.elapsedMs / 1000).toFixed(1)} s
                </span>
                <button className="small-btn grow-right" disabled={!result.rows.length}
                        onClick={() => downloadCsv(result, saved?.name ?? "query")}>
                  Download CSV</button>
              </div>
              <ResultGrid result={result} />
            </section>
          )}
        </section>
      </div>
    </div>
  );
}
