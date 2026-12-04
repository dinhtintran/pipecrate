import {
  CopySimple, FloppyDisk, MagicWand, Play, Plus, Trash,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api, ApiError, message, type SavedQuery, type SqlResult, type SqlSchemaTree,
} from "../../api";
import { go } from "../../components";
import { setAddress } from "../../router";
import { ALT, CodeEditor, type EditorHandle, MOD } from "../../editor";
import { ResizeHandle, useStoredHeight } from "../../editor/ResizeHandle";
import { offsetOf, statements } from "../../editor/statements";
import { ResultPanel, type SqlError } from "./ResultPanel";
import { quoteIdent, SchemaTree } from "./SchemaTree";
import { Select } from "../../Select";

const DRAFT_KEY = "pipecrate.sql.draft";
const STARTER = "-- Query the lakehouse. Press Ctrl+Enter (⌘+Enter) to run.\nSELECT 1";

function readDraft(): string {
  try { return localStorage.getItem(DRAFT_KEY) ?? STARTER; } catch { return STARTER; }
}
function writeDraft(text: string) {
  try { localStorage.setItem(DRAFT_KEY, text); } catch { /* private mode: keep in memory */ }
}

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
  const [ranLabel, setRanLabel] = useState("");
  const [naming, setNaming] = useState<"" | "save" | "saveAs">("");
  const [name, setName] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [cursor, setCursor] = useState({ line: 1, column: 1 });
  const [height, setHeight] = useStoredHeight("pipecrate.sql.height", 300, 140);
  const editor = useRef<EditorHandle>(null);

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

  const parts = useMemo(() => statements(text), [text]);
  const labelOf = (from: number) =>
    `Statement ${parts.findIndex((p) => p.from === from) + 1} of ${parts.length}`;
  const dirty = saved ? saved.sql !== text || (saved.schema ?? null) !== schema : false;
  function edit(value: string) {
    setText(value);
    if (!saved) writeDraft(value);
  }

  /** Run the given SQL, the selection, or the statement under the cursor. `base` is where
   * the SQL starts in the editor, so an error can point at its place there. */
  async function run(given?: { sql: string; base: number | null; label: string }) {
    let job = given;
    if (!job) {
      const selected = editor.current?.selection() ?? "";
      if (selected.trim()) job = { sql: selected, base: null, label: "Selection" };
      else if (parts.length > 1) {
        const s = editor.current?.statement() ?? parts[0];
        job = { sql: s.text, base: s.from, label: labelOf(s.from) };
      } else job = { sql: text, base: 0, label: "" };
    }
    if (!job.sql.trim()) return;
    setRunning(true);
    setRanLabel(job.label);
    setError(null);
    setNotice("");
    try {
      setResult(await api.runSql(job.sql, schema));
    } catch (e) {
      setResult(null);
      const detail = e instanceof ApiError ? e.detail : {};
      const line = typeof detail.line === "number" ? detail.line : null;
      // Trino starts its message with a place in the statement; the panel shows the place in
      // the editor instead.
      const text = message(e).replace(/^line \d+:\d+: /, "");
      const column = typeof detail.column === "number" ? detail.column : 1;
      if (line && job.base !== null) {
        const offset = job.base + offsetOf(job.sql, line, column);
        const before = text.slice(0, offset);
        setError({ message: text, offset, line: before.split("\n").length,
                   column: offset - before.lastIndexOf("\n") });
        editor.current?.select(offset, offset + 1);
      } else {
        setError({ message: text, line, column });
      }
    } finally {
      setRunning(false);
    }
  }

  function preview(schemaName: string, table: string) {
    const statement = `SELECT *\nFROM ${quoteIdent(schemaName)}.${quoteIdent(table)}\nLIMIT 100`;
    edit(statement);
    run({ sql: statement, base: 0, label: "Preview" });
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
      if (!saved || asNew) setAddress(`/sql/${result.id}`);
    } catch (e) {
      setError({ message: message(e) });
    }
  }

  async function remove() {
    if (!saved) return;
    try {
      await api.deleteQuery(saved.id);
      setConfirmDelete(false);
      go("/sql");
    } catch (e) {
      setError({ message: message(e) });
    }
  }

  const startNaming = () => {
    setName(saved ? `${saved.name} (copy)` : "");
    setNaming(saved ? "saveAs" : "save");
  };

  return (
    <div className="page sql-page">
      <header className="page-head row between wrap">
        <div>
          <h1>{saved ? saved.name : "SQL"}{dirty && <span className="dirty-dot"
            title="Unsaved changes" aria-label="Unsaved changes" />}</h1>
          <p className="muted">Query the lakehouse with SQL (Trino). The editor can read
            tables but not change them.</p>
        </div>
        <div className="row wrap">
          <Select className="auto saved-queries" ariaLabel="Saved queries"
                  value={saved ? String(saved.id) : ""} disabled={!queries.length}
                  placeholder={queries.length ? "Open a saved query…" : "No saved queries"}
                  onChange={(v) => go(v ? `/sql/${v}` : "/sql")}
                  options={queries.map((q) => ({ value: String(q.id), label: q.name }))} />
          {saved && <button onClick={() => go("/sql")}><Plus size={14} aria-hidden />New query</button>}
        </div>
      </header>

      <div className="sql-layout">
        <SchemaTree tree={tree} error={treeError} onReload={loadTree}
                    onPreview={preview} onInsert={(t) => editor.current?.insert(t)} />

        <section className="sql-work">
          <div className="card editor-card">
            <div className="editor-toolbar">
              <button className="primary run-btn" disabled={running || !text.trim()}
                      onClick={() => run()} title={`Run (${MOD}+Enter)`}>
                <Play size={13} weight="fill" aria-hidden />Run<kbd>{MOD}↵</kbd></button>
              <button className="ghost" onClick={() => editor.current?.format()}
                      title={`Format the SQL, or the selection (Shift+${ALT}+F)`}>
                <MagicWand size={15} aria-hidden />Format</button>
              <span className="sep" aria-hidden />
              <label className="field-inline">
                <span>Schema</span>
                <Select value={schema ?? ""} onChange={(v) => setSchema(v || null)} ariaLabel="Schema"
                        title="Tables without a schema name are looked up here"
                        options={[{ value: "", label: "(none)" },
                                  ...(tree?.schemas ?? []).map((s) => ({ value: s.name, label: s.name }))]} />
              </label>
              <span className="grow-right row">
                {saved && <button className="ghost" disabled={!dirty} onClick={() => save(false)}>
                  <FloppyDisk size={15} aria-hidden />Save</button>}
                <button className="ghost" onClick={startNaming}>
                  {saved ? <><CopySimple size={15} aria-hidden />Save as…</>
                    : <><FloppyDisk size={15} aria-hidden />Save…</>}</button>
                {saved && <button className="ghost danger icon-only" title="Delete this query"
                                  aria-label="Delete this query"
                                  onClick={() => setConfirmDelete(true)}>
                  <Trash size={15} aria-hidden /></button>}
              </span>
            </div>
            {naming && (
              <form className="editor-strip" onSubmit={(e) => { e.preventDefault(); save(true); }}>
                <input autoFocus value={name} maxLength={100} placeholder="Name of the query"
                       aria-label="Query name" onChange={(e) => setName(e.target.value)} />
                <button className="primary" disabled={!name.trim()}>Save</button>
                <button type="button" onClick={() => setNaming("")}>Cancel</button>
              </form>
            )}
            {confirmDelete && (
              <div className="editor-strip warn">
                <span className="grow">Delete the saved query "{saved?.name}"? This cannot be
                  undone.</span>
                <button onClick={() => setConfirmDelete(false)}>Keep it</button>
                <button className="danger solid" onClick={remove}>Delete</button>
              </div>
            )}
            <div className="editor-box" style={{ height }}>
              <CodeEditor ref={editor} className="fill" language="sql" value={text}
                          onChange={edit} onRun={() => run()} statements
                          onRunStatement={(s) => run({ sql: s.text, base: s.from,
                                                       label: labelOf(s.from) })}
                          onCursor={setCursor} schemaTree={tree} defaultSchema={schema}
                          onFormatError={(m) => setError({ message: m })} ariaLabel="SQL" />
            </div>
            <ResizeHandle height={height} onResize={setHeight} label="Editor height" />
            <div className="editor-status">
              <span>Ln {cursor.line}, Col {cursor.column}</span>
              {parts.length > 1 && <span>{parts.length} statements · {MOD}+Enter runs the
                highlighted one</span>}
              <span className="grow-right">Trino SQL · read-only</span>
              <span>
                <span className={`dot ${saved ? (dirty ? "warn" : "ok") : ""}`} aria-hidden />
                {saved ? (dirty ? "Unsaved changes" : "Saved") : "Draft kept in this browser"}
              </span>
            </div>
          </div>

          {notice && <div className="banner ok" role="status">{notice}</div>}
          <ResultPanel result={result} error={error} running={running} label={ranLabel}
                       name={saved?.name ?? "query"} onGoTo={(o) => editor.current?.select(o, o + 1)} />
        </section>
      </div>
    </div>
  );
}
