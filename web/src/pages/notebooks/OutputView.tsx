import type { CellOutput, OutputItem, TableData } from "../../api";
import { downloadCsv, ResultGrid } from "../sql/ResultGrid";

const IMAGE_MIMES = new Set(["image/png", "image/jpeg", "image/svg+xml"]);

function Table({ item, name }: { item: TableData; name: string }) {
  return (
    <div className="cell-table">
      <ResultGrid result={item} />
      <div className="cell-table-foot">
        <span className="muted small">
          {item.rowCount.toLocaleString()} row{item.rowCount === 1 ? "" : "s"}
          {item.truncated && ` (first ${item.rows.length.toLocaleString()} shown)`}
        </span>
        {item.rows.length > 0 && (
          <button className="link small" onClick={() => downloadCsv(item, name)}>
            Download CSV</button>
        )}
      </div>
    </div>
  );
}

function Item({ item, name }: { item: OutputItem; name: string }) {
  switch (item.type) {
    case "stream":
      return <pre className={`cell-text${item.name === "stderr" ? " stderr" : ""}`}>{item.text}</pre>;
    case "text":
      return <pre className="cell-text">{item.text}</pre>;
    case "table":
      return <Table item={item} name={name} />;
    case "image":
      // Only image types are shown, as <img>: an image cannot run scripts there.
      return IMAGE_MIMES.has(item.mime)
        ? <img className="cell-image" alt="Chart or image produced by the cell"
               src={`data:${item.mime};base64,${item.data}`} />
        : null;
    case "error":
      return (
        <div className="cell-error" role="alert">
          <strong>{item.ename}</strong>{item.evalue && `: ${item.evalue}`}
          {item.line ? <span className="small"> (line {item.line}, column {item.column})</span>
            : null}
          {item.traceback && (
            <details>
              <summary className="small">Details</summary>
              <pre className="cell-text">{item.traceback}</pre>
            </details>
          )}
        </div>
      );
    default:
      return null;
  }
}

export function OutputView({ output, name }: { output: CellOutput; name: string }) {
  return (
    <div className="cell-output">
      {output.session === "restarted" && (
        <p className="banner warn small">Python had stopped after being unused for a while,
          so this cell ran in a new session. Variables from earlier cells are gone: run them
          again first.</p>
      )}
      {output.items.map((item, i) => <Item key={i} item={item} name={name} />)}
      {output.items.length === 0 && output.status === "ok" && (
        <p className="muted small">Done, no output.</p>
      )}
    </div>
  );
}
