import {
  CheckCircle, CircleNotch, DownloadSimple, Rows, Timer, Warning, WarningCircle,
} from "@phosphor-icons/react";
import type { SqlResult } from "../../api";
import { MOD } from "../../editor";
import { downloadCsv, ResultGrid } from "./ResultGrid";

export interface SqlError {
  message: string;
  /** Where in the editor's text the error is, when it is known. */
  line?: number | null;
  column?: number | null;
  offset?: number | null;
}

/** The results of the last run: rows, an error, a running state, or a hint to run. */
export function ResultPanel({ result, error, running, label, name, onGoTo }: {
  result: SqlResult | null;
  error: SqlError | null;
  running: boolean;
  /** What ran, e.g. "Statement 2 of 3". */
  label: string;
  name: string;
  onGoTo: (offset: number) => void;
}) {
  return (
    <section className="card result-panel" aria-label="Results" aria-busy={running}>
      <header className="result-head">
        <span className="result-tab">Results</span>
        {running && <span className="result-chip"><CircleNotch size={13} className="spin" aria-hidden />
          Running{label ? ` ${label.toLowerCase()}` : ""}…</span>}
        {!running && result && (
          <>
            <span className="result-chip ok"><CheckCircle size={13} weight="fill" aria-hidden />
              {label || "Done"}</span>
            <span className="result-chip"><Rows size={13} aria-hidden />
              {result.rowCount.toLocaleString()} row{result.rowCount === 1 ? "" : "s"}</span>
            <span className="result-chip"><Timer size={13} aria-hidden />
              {(result.elapsedMs / 1000).toFixed(2)} s</span>
            {result.truncated && (
              <span className="result-chip warn" title="Add a LIMIT or a filter to see the rest">
                <Warning size={13} aria-hidden />First {result.rows.length.toLocaleString()} rows
              </span>
            )}
          </>
        )}
        {!running && error && <span className="result-chip error"><WarningCircle size={13} weight="fill"
          aria-hidden />Failed</span>}
        <button className="ghost grow-right" disabled={!result?.rows.length || running}
                onClick={() => result && downloadCsv(result, name)}>
          <DownloadSimple size={15} aria-hidden />CSV</button>
      </header>
      {running && <div className="result-progress" aria-hidden />}
      {error && !running && (
        <div className="result-error" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <div>
            <p className="result-error-text">{error.message}</p>
            {error.line ? (
              <p className="small">
                Line {error.line}, column {error.column ?? 1}
                {error.offset != null && (
                  <> · <button className="link small" onClick={() => onGoTo(error.offset!)}>
                    Show in the editor</button></>
                )}
              </p>
            ) : null}
          </div>
        </div>
      )}
      {result && !error && <ResultGrid result={result} />}
      {!result && !error && !running && (
        <div className="result-empty">
          <p>Run a query to see its rows here.</p>
          <p className="small muted">
            <kbd>{MOD}</kbd><kbd>Enter</kbd> runs the statement under the cursor, or the
            selected text.
          </p>
        </div>
      )}
    </section>
  );
}
