import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, type Cell, type CellOutput, type CellType, message, type PythonStatus, type SqlSchemaTree,
} from "../../api";
import { go } from "../../components";
import { quoteIdent, SchemaTree } from "../sql/SchemaTree";
import { CellView } from "./CellView";
import { newCellId, type SaveState, useNotebook } from "./useNotebook";

const SAVE_TEXT: Record<SaveState, string> = {
  saved: "All changes saved", pending: "Unsaved changes…", saving: "Saving…",
  error: "Not saved",
};
const PYTHON_TEXT = { off: "Python: not started", idle: "Python: ready", busy: "Python: running" };

function blank(type: CellType, schema: string | null = null): Cell {
  return { id: newCellId(), type, source: "", schema: type === "sql" ? schema : null,
           output: null };
}

function failed(text: string): CellOutput {
  return { status: "error", elapsedMs: 0,
           items: [{ type: "error", ename: "Could not run", evalue: text, traceback: "" }] };
}

export function NotebookPage({ id }: { id: number }) {
  const { info, doc, docRef, loadError, state, saveError, change, flush } = useNotebook(id);
  const [tree, setTree] = useState<SqlSchemaTree | null>(null);
  const [treeError, setTreeError] = useState("");
  const [python, setPython] = useState<PythonStatus | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [deleted, setDeleted] = useState<{ cell: Cell; index: number } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const editors = useRef(new Map<string, HTMLTextAreaElement>());
  const focused = useRef<string | null>(null);
  const stopAll = useRef(false);

  const loadTree = useCallback(() => {
    setTreeError("");
    api.sqlSchema().then(setTree).catch((e) => setTreeError(message(e)));
  }, []);
  useEffect(loadTree, [loadTree]);
  useEffect(() => { if (info) setPython(info.python); }, [info]);

  const schemas = tree?.schemas.map((s) => s.name) ?? [];
  const defaultSchema = schemas.includes("raw") ? "raw" : schemas[0] ?? null;
  const cells = doc?.cells ?? [];

  const update = (cellId: string, patch: Partial<Cell>) =>
    change((d) => ({ ...d, cells: d.cells.map((c) => (c.id === cellId ? { ...c, ...patch } : c)) }));

  function insertCell(at: number, cell: Cell) {
    change((d) => ({ ...d, cells: [...d.cells.slice(0, at), cell, ...d.cells.slice(at)] }));
    requestAnimationFrame(() => editors.current.get(cell.id)?.focus());
    return cell;
  }

  function move(index: number, by: number) {
    change((d) => {
      const next = [...d.cells];
      const [cell] = next.splice(index, 1);
      next.splice(index + by, 0, cell);
      return { ...d, cells: next };
    });
  }

  function remove(index: number) {
    const cell = cells[index];
    change((d) => ({ ...d, cells: d.cells.filter((c) => c.id !== cell.id) }));
    setDeleted({ cell, index });
  }

  async function run(cellId: string): Promise<boolean> {
    const cell = docRef.current?.cells.find((c) => c.id === cellId);
    if (!cell) return false;
    setRunning(cellId);
    setError("");
    if (cell.type === "python") setPython((p) => (p ? { ...p, state: "busy" } : p));
    let output: CellOutput;
    try {
      output = await api.runCell(id, { type: cell.type, source: cell.source,
                                       schema: cell.schema });
    } catch (e) {
      output = failed(message(e));
    }
    update(cellId, { output });
    setRunning(null);
    if (cell.type === "python") api.pythonStatus(id).then(setPython).catch(() => undefined);
    return output.status === "ok";
  }

  async function runNext(index: number) {
    const cell = cells[index];
    const next = cells[index + 1];
    if (next) editors.current.get(next.id)?.focus();
    else insertCell(index + 1, blank(cell.type, cell.schema));
    await run(cell.id);
  }

  async function runAll() {
    stopAll.current = false;
    for (const cell of docRef.current?.cells ?? []) {
      if (stopAll.current || !cell.source.trim()) continue;
      if (!(await run(cell.id))) break;
    }
  }

  async function stop() {
    stopAll.current = true;
    await api.interruptPython(id).then(setPython).catch((e) => setError(message(e)));
  }

  async function restart() {
    setError("");
    try {
      setPython(await api.restartPython(id));
    } catch (e) {
      setError(message(e));
    }
  }

  function insertText(text: string) {
    const cellId = focused.current;
    const el = cellId ? editors.current.get(cellId) : null;
    const cell = cells.find((c) => c.id === cellId);
    if (!el || !cell) return;
    const { selectionStart: start, selectionEnd: end } = el;
    update(cell.id, { source: cell.source.slice(0, start) + text + cell.source.slice(end) });
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + text.length, start + text.length);
    });
  }

  function preview(schema: string, table: string) {
    const cell = insertCell(cells.length, {
      ...blank("sql", schema), source: `SELECT *\nFROM ${quoteIdent(schema)}.${quoteIdent(table)}\nLIMIT 100` });
    setTimeout(() => run(cell.id), 0);
  }

  async function removeNotebook() {
    try {
      await api.deleteNotebook(id);
      go("#/notebooks");
    } catch (e) {
      setError(message(e));
    }
  }

  if (loadError) return <div className="page"><div className="banner error">{loadError}</div></div>;
  if (!doc || !info) return <div className="page"><p className="muted">Loading…</p></div>;
  const pythonReady = !!python?.available;
  const busy = running !== null;

  const addBar = (at: number) => (
    <div className="nb-add" role="group" aria-label="Add a cell">
      <button className="link small" onClick={() => insertCell(at, blank("sql", defaultSchema))}>
        + SQL</button>
      <button className="link small" disabled={!pythonReady}
              onClick={() => insertCell(at, blank("python"))}>+ Python</button>
    </div>
  );

  return (
    <div className="page wide">
      <header className="page-head">
        <a className="back" href="#/notebooks">← Notebooks</a>
        <div className="row between wrap">
          <input className="nb-title" aria-label="Notebook name" value={doc.name} maxLength={100}
                 onChange={(e) => change((d) => ({ ...d, name: e.target.value }))}
                 onBlur={() => { if (!doc.name.trim()) change((d) => ({ ...d, name: info.name })); }} />
          <span className={`small ${state === "error" ? "error-text" : "muted"}`} role="status">
            {SAVE_TEXT[state]}</span>
        </div>
        <div className="row wrap nb-toolbar">
          <button className="primary" disabled={busy || cells.length === 0} onClick={runAll}>
            Run all</button>
          {busy && <button onClick={stop}>Stop</button>}
          {pythonReady && (
            <>
              <span className={`badge${python?.state === "busy" ? " badge-info" : ""}`}>
                {python?.state === "busy" && <span className="pulse" aria-hidden />}
                {PYTHON_TEXT[python?.state ?? "off"]}</span>
              <button className="small-btn" disabled={python?.state === "off"} onClick={restart}
                      title="Clear all Python variables">Restart Python</button>
            </>
          )}
          <span className="grow-right row wrap">
            <button className="small-btn" onClick={() => change((d) => ({
              ...d, cells: d.cells.map((c) => ({ ...c, output: null })) }))}>Clear outputs</button>
            <button className="small-btn danger" onClick={() => setConfirmDelete(true)}>
              Delete…</button>
          </span>
        </div>
      </header>

      {confirmDelete && (
        <div className="banner warn row between wrap">
          <span>Delete the notebook "{doc.name}" and all its cells? This cannot be undone.</span>
          <span className="row">
            <button onClick={() => setConfirmDelete(false)}>Keep it</button>
            <button className="danger solid" onClick={removeNotebook}>Delete</button>
          </span>
        </div>
      )}
      {saveError && (
        <div className="banner error row between wrap" role="alert">
          <span>{saveError.message}</span>
          {saveError.conflict ? <button onClick={() => window.location.reload()}>Reload</button>
            : <button onClick={flush}>Try again</button>}
        </div>
      )}
      {error && <div className="banner error" role="alert">{error}</div>}
      {deleted && (
        <div className="banner row between wrap" role="status">
          <span>Cell deleted.</span>
          <button className="small-btn" onClick={() => {
            insertCell(Math.min(deleted.index, cells.length), deleted.cell);
            setDeleted(null);
          }}>Undo</button>
        </div>
      )}

      <div className="sql-layout">
        <SchemaTree tree={tree} error={treeError} onReload={loadTree} onPreview={preview}
                    onInsert={insertText} />
        <div className="nb-cells">
          {cells.length === 0 && (
            <section className="card empty-state">
              <p>This notebook has no cells. Add one to start.</p>
            </section>
          )}
          {cells.map((cell, index) => (
            <div key={cell.id}>
              <CellView cell={cell} index={index} count={cells.length}
                        running={running === cell.id} busy={busy} pythonReady={pythonReady}
                        schemas={schemas} notebook={doc.name}
                        editorRef={(el) => {
                          if (el) editors.current.set(cell.id, el);
                          else editors.current.delete(cell.id);
                        }}
                        onChange={(patch) => update(cell.id, patch)}
                        onRun={() => run(cell.id)} onRunNext={() => runNext(index)}
                        onMove={(by) => move(index, by)} onDelete={() => remove(index)}
                        onFocus={() => { focused.current = cell.id; }} />
              {addBar(index + 1)}
            </div>
          ))}
          {cells.length === 0 && addBar(0)}
          <p className="muted small">
            In Python, <code>sql("SELECT …")</code> returns a pandas DataFrame of the lakehouse.
            Shift+Enter runs a cell and moves to the next.
          </p>
        </div>
      </div>
    </div>
  );
}
