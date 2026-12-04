import {
  ArrowDown, ArrowUp, CheckCircle, CircleNotch, MagicWand, Play, Trash, WarningCircle,
} from "@phosphor-icons/react";
import type { Ref } from "react";
import type { Cell, CellType, SqlSchemaTree } from "../../api";
import { ALT, CodeEditor, type EditorHandle, MOD } from "../../editor";
import { OutputView } from "./OutputView";

const PLACEHOLDER: Record<CellType, string> = {
  sql: "SELECT * FROM my_table LIMIT 100",
  python: 'df = sql("SELECT * FROM my_table")\ndf.describe()',
};

export function CellView({ cell, index, count, running, busy, pythonReady, tree, notebook,
                           editorRef, onChange, onRun, onRunNext, onMove, onDelete, onFocus,
                           onFormat, onError }: {
  cell: Cell;
  index: number;
  count: number;
  running: boolean;
  /** Another cell is running. */
  busy: boolean;
  pythonReady: boolean;
  tree: SqlSchemaTree | null;
  notebook: string;
  editorRef: Ref<EditorHandle>;
  onChange: (patch: Partial<Cell>) => void;
  onRun: () => void;
  onRunNext: () => void;
  onMove: (by: number) => void;
  onDelete: () => void;
  onFocus: () => void;
  onFormat: () => void;
  onError: (message: string) => void;
}) {
  const canRun = !busy && (cell.type === "sql" || pythonReady);
  const execCount = cell.output?.executionCount;
  const status = running ? "running" : cell.output?.status;
  const schemas = tree?.schemas.map((s) => s.name) ?? [];

  return (
    <section className={`nb-cell${running ? " running" : ""}${status === "error" ? " failed" : ""}`}
             aria-label={`Cell ${index + 1}`}>
      <div className="nb-gutter">
        <button className="nb-run" disabled={!canRun} onClick={onRun}
                aria-label={`Run cell ${index + 1}`}
                title={cell.type === "python" && !pythonReady ? "Python is not set up"
                  : `Run (${MOD}+Enter) · Shift+Enter runs and moves on`}>
          {running ? <CircleNotch size={15} className="spin" aria-hidden />
            : <Play size={13} weight="fill" aria-hidden />}
        </button>
        <span className="nb-exec" aria-label={execCount ? `Run ${execCount}` : undefined}>
          {running ? "[*]" : cell.type === "python" && execCount ? `[${execCount}]` : ""}
        </span>
      </div>

      <div className="nb-main">
        <div className="nb-cell-head">
          <select className={`lang-chip ${cell.type}`} aria-label="Cell language"
                  value={cell.type}
                  onChange={(e) => onChange({ type: e.target.value as CellType, output: null })}>
            <option value="sql">SQL</option>
            <option value="python">Python</option>
          </select>
          {cell.type === "sql" && (
            <select className="nb-schema" aria-label="Default schema" value={cell.schema ?? ""}
                    title="Tables without a schema name are looked up here"
                    onChange={(e) => onChange({ schema: e.target.value || null })}>
              <option value="">No default schema</option>
              {schemas.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          )}
          {status === "ok" && cell.output && (
            <span className="nb-status ok"><CheckCircle size={13} weight="fill" aria-hidden />
              {(cell.output.elapsedMs / 1000).toFixed(1)} s</span>
          )}
          {status === "error" && (
            <span className="nb-status error"><WarningCircle size={13} weight="fill" aria-hidden />
              Failed</span>
          )}
          <span className="nb-cell-tools">
            <button className="icon-btn" title={`Format (Shift+${ALT}+F)`} aria-label="Format cell"
                    onClick={onFormat}><MagicWand size={15} aria-hidden /></button>
            <button className="icon-btn" aria-label="Move up" title="Move up"
                    disabled={index === 0} onClick={() => onMove(-1)}>
              <ArrowUp size={15} aria-hidden /></button>
            <button className="icon-btn" aria-label="Move down" title="Move down"
                    disabled={index === count - 1} onClick={() => onMove(1)}>
              <ArrowDown size={15} aria-hidden /></button>
            <button className="icon-btn danger" aria-label="Delete cell" title="Delete cell"
                    onClick={onDelete}><Trash size={15} aria-hidden /></button>
          </span>
        </div>
        <div className="nb-editor">
          <CodeEditor ref={editorRef} className="auto" language={cell.type} value={cell.source}
                      placeholder={PLACEHOLDER[cell.type]} onChange={(source) => onChange({ source })}
                      onRun={() => { if (canRun) onRun(); }}
                      onRunNext={() => { if (canRun) onRunNext(); }}
                      onFocus={onFocus} onFormatError={onError}
                      schemaTree={cell.type === "sql" ? tree : null}
                      defaultSchema={cell.schema}
                      ariaLabel={`${cell.type === "sql" ? "SQL" : "Python"} code of cell ${index + 1}`} />
        </div>
        {cell.type === "python" && !pythonReady && (
          <p className="muted small nb-note">Python is not set up on this platform; only SQL
            cells run.</p>
        )}
        {cell.output && <OutputView output={cell.output} name={notebook} />}
      </div>
    </section>
  );
}
