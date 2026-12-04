import {
  ArrowCounterClockwise, Broom, CircleNotch, CloudCheck, Play, Plus, Stop, Trash, WarningCircle,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, type Cell, type CellOutput, type CellType, message, type PythonStatus, type SqlSchemaTree,
} from "../../api";
import { go } from "../../components";
import type { EditorHandle } from "../../editor";
import { quoteIdent, SchemaTree } from "../sql/SchemaTree";
import { CellView } from "./CellView";
import { newCellId, type SaveState, useNotebook } from "./useNotebook";

const SAVE_TEXT: Record<SaveState, string> = {
  saved: "All changes saved", pending: "Unsaved changes…", saving: "Saving…",
  error: "Not saved",
};
const PYTHON_TEXT = { off: "Python not started", idle: "Python ready", busy: "Python running" };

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
  const editors = useRef(new Map<string, EditorHandle>());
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
    const cellId = focused.current ?? cells[cells.length - 1]?.id;
    if (cellId) editors.current.get(cellId)?.insert(text);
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
      <button onClick={() => insertCell(at, blank("sql", defaultSchema))}>
        <Plus size={12} weight="bold" aria-hidden />SQL</button>
      <button disabled={!pythonReady} onClick={() => insertCell(at, blank("python"))}>
        <Plus size={12} weight="bold" aria-hidden />Python</button>
    </div>
  );
  const saveIcon = state === "saved" ? <CloudCheck size={15} aria-hidden />
    : state === "error" ? <WarningCircle size={15} aria-hidden />
      : <CircleNotch size={14} className="spin" aria-hidden />;

  return (
    <div className="page nb-page">
      <header className="page-head nb-head">
        <a className="back" href="#/notebooks">← Notebooks</a>
        <div className="row between wrap">
          <input className="nb-title" aria-label="Notebook name" value={doc.name} maxLength={100}
                 onChange={(e) => change((d) => ({ ...d, name: e.target.value }))}
                 onBlur={() => { if (!doc.name.trim()) change((d) => ({ ...d, name: info.name })); }} />
          <span className={`nb-save ${state}`} role="status">{saveIcon}{SAVE_TEXT[state]}</span>
        </div>
      </header>
      <div className="nb-toolbar" role="toolbar" aria-label="Notebook">
        <button className="primary" disabled={busy || cells.length === 0} onClick={runAll}>
          <Play size={13} weight="fill" aria-hidden />Run all</button>
        {busy && <button onClick={stop}><Stop size={13} weight="fill" aria-hidden />Stop</button>}
        <span className="sep" aria-hidden />
        <button className="ghost" onClick={() => insertCell(cells.length, blank("sql", defaultSchema))}>
          <Plus size={14} aria-hidden />SQL</button>
        <button className="ghost" disabled={!pythonReady}
                onClick={() => insertCell(cells.length, blank("python"))}>
          <Plus size={14} aria-hidden />Python</button>
        {pythonReady && (
          <>
            <span className="sep" aria-hidden />
            <span className={`kernel ${python?.state ?? "off"}`} title="The Python session of this notebook">
              <span className="kernel-dot" aria-hidden />{PYTHON_TEXT[python?.state ?? "off"]}</span>
            <button className="ghost icon-only" disabled={python?.state === "off"} onClick={restart}
                    title="Restart Python (clears all variables)" aria-label="Restart Python">
              <ArrowCounterClockwise size={15} aria-hidden /></button>
          </>
        )}
        <span className="grow-right row">
          <button className="ghost" onClick={() => change((d) => ({
            ...d, cells: d.cells.map((c) => ({ ...c, output: null })) }))}>
            <Broom size={15} aria-hidden />Clear outputs</button>
          <button className="ghost danger icon-only" onClick={() => setConfirmDelete(true)}
                  title="Delete this notebook" aria-label="Delete this notebook">
            <Trash size={15} aria-hidden /></button>
        </span>
      </div>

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
            <section className="nb-empty">
              <p>This notebook has no cells yet.</p>
              <p className="small muted">Add a SQL cell to query the lakehouse, or a Python cell
                to work with the rows in pandas.</p>
            </section>
          )}
          {cells.map((cell, index) => (
            <div key={cell.id}>
              <CellView cell={cell} index={index} count={cells.length}
                        running={running === cell.id} busy={busy} pythonReady={pythonReady}
                        tree={tree} notebook={doc.name}
                        editorRef={(handle) => {
                          if (handle) editors.current.set(cell.id, handle);
                          else editors.current.delete(cell.id);
                        }}
                        onFormat={() => editors.current.get(cell.id)?.format()}
                        onError={setError}
                        onChange={(patch) => update(cell.id, patch)}
                        onRun={() => run(cell.id)} onRunNext={() => runNext(index)}
                        onMove={(by) => move(index, by)} onDelete={() => remove(index)}
                        onFocus={() => { focused.current = cell.id; }} />
              {addBar(index + 1)}
            </div>
          ))}
          {cells.length === 0 && addBar(0)}
          <p className="muted small nb-tip">
            In Python, <code>sql("SELECT …")</code> returns a pandas DataFrame of the lakehouse.{" "}
            <kbd>Shift</kbd><kbd>Enter</kbd> runs a cell and moves to the next.
          </p>
        </div>
      </div>
    </div>
  );
}
