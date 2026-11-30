import { Play } from "@phosphor-icons/react";
import type { KeyboardEvent, Ref } from "react";
import type { Cell, CellType } from "../../api";
import { OutputView } from "./OutputView";

const PLACEHOLDER: Record<CellType, string> = {
  sql: "SELECT * FROM my_table LIMIT 100",
  python: 'df = sql("SELECT * FROM my_table")\ndf.describe()',
};

export function CellView({ cell, index, count, running, busy, pythonReady, schemas, notebook,
                           editorRef, onChange, onRun, onRunNext, onMove, onDelete, onFocus }: {
  cell: Cell;
  index: number;
  count: number;
  running: boolean;
  /** Another cell is running. */
  busy: boolean;
  pythonReady: boolean;
  schemas: string[];
  notebook: string;
  editorRef: Ref<HTMLTextAreaElement>;
  onChange: (patch: Partial<Cell>) => void;
  onRun: () => void;
  onRunNext: () => void;
  onMove: (by: number) => void;
  onDelete: () => void;
  onFocus: () => void;
}) {
  const lines = cell.source.split("\n").length;
  const canRun = !busy && (cell.type === "sql" || pythonReady);

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && event.shiftKey) {
      event.preventDefault();
      if (canRun) onRunNext();
    } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      if (canRun) onRun();
    } else if (event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      const el = event.currentTarget;
      const indent = cell.type === "python" ? "    " : "  ";
      const { selectionStart: start, selectionEnd: end } = el;
      onChange({ source: cell.source.slice(0, start) + indent + cell.source.slice(end) });
      requestAnimationFrame(() => el.setSelectionRange(start + indent.length,
                                                       start + indent.length));
    }
  }

  const execCount = cell.output?.executionCount;
  return (
    <section className={`card nb-cell${running ? " running" : ""}`}
             aria-label={`Cell ${index + 1}`}>
      <div className="nb-cell-bar">
        <button className="primary small-btn" disabled={!canRun} onClick={onRun}
                title={cell.type === "python" && !pythonReady ? "Python is not set up"
                  : "Run (Ctrl+Enter); Shift+Enter runs and moves on"}>
          {running ? "Running…" : <><Play size={13} weight="fill" aria-hidden />Run</>}</button>
        <select className="auto" aria-label="Cell language" value={cell.type}
                onChange={(e) => onChange({ type: e.target.value as CellType, output: null })}>
          <option value="sql">SQL</option>
          <option value="python">Python</option>
        </select>
        {cell.type === "sql" && (
          <select className="auto" aria-label="Default schema" value={cell.schema ?? ""}
                  onChange={(e) => onChange({ schema: e.target.value || null })}>
            <option value="">No default schema</option>
            {schemas.map((s) => <option key={s} value={s}>Schema: {s}</option>)}
          </select>
        )}
        <span className="muted small nb-count">
          {cell.type === "python" && execCount ? `[${execCount}]` : ""}
          {cell.output && !running && ` ${(cell.output.elapsedMs / 1000).toFixed(1)} s`}
        </span>
        <span className="grow-right row">
          <button className="small-btn" aria-label="Move up" title="Move up"
                  disabled={index === 0} onClick={() => onMove(-1)}>↑</button>
          <button className="small-btn" aria-label="Move down" title="Move down"
                  disabled={index === count - 1} onClick={() => onMove(1)}>↓</button>
          <button className="small-btn" aria-label="Delete cell" title="Delete cell"
                  onClick={onDelete}>✕</button>
        </span>
      </div>
      <textarea ref={editorRef} className="nb-editor" value={cell.source} spellCheck={false}
                aria-label={`${cell.type === "sql" ? "SQL" : "Python"} code of cell ${index + 1}`}
                placeholder={PLACEHOLDER[cell.type]} rows={Math.min(30, Math.max(3, lines + 1))}
                onChange={(e) => onChange({ source: e.target.value })} onKeyDown={onKey}
                onFocus={onFocus} />
      {cell.type === "python" && !pythonReady && (
        <p className="muted small">Python is not set up on this platform; only SQL cells run.</p>
      )}
      {cell.output && <OutputView output={cell.output} name={notebook} />}
    </section>
  );
}
