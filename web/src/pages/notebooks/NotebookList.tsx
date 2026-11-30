import { useEffect, useState } from "react";
import { api, message, type NotebookSummary } from "../../api";
import { go, when } from "../../components";

const KIND = { sql: "SQL", python: "Python" } as const;

export function NotebookList() {
  const [rows, setRows] = useState<NotebookSummary[] | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  useEffect(() => { api.notebooks().then(setRows).catch((e) => setError(message(e))); }, []);

  async function create() {
    setCreating(true);
    setError("");
    try {
      const nb = await api.createNotebook();
      go(`#/notebooks/${nb.id}`);
    } catch (e) {
      setError(message(e));
      setCreating(false);
    }
  }

  const newButton = (
    <button className="primary" disabled={creating} onClick={create}>
      {creating ? "Creating…" : "New notebook"}</button>
  );
  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1>Notebooks</h1>
          <p className="muted">Explore the lakehouse step by step with SQL and Python cells,
            and keep the results next to the code.</p>
        </div>
        {newButton}
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No notebooks yet</strong></p>
          <p>A notebook mixes SQL queries, Python code, tables and charts on one page.</p>
          {newButton}
        </section>
      ) : (
        <section className="card flush">
          <table className="table">
            <thead><tr><th>Name</th><th className="hide-sm">Cells</th><th>Changed</th></tr></thead>
            <tbody>
              {rows.map((nb) => (
                <tr key={nb.id} className="clickable" onClick={() => go(`#/notebooks/${nb.id}`)}>
                  <td><a className="name-cell" href={`#/notebooks/${nb.id}`}>
                    <strong>{nb.name}</strong></a></td>
                  <td className="hide-sm">
                    <span className="small">{nb.cellCount} cell{nb.cellCount === 1 ? "" : "s"}</span>
                    {nb.kinds.map((k) => <span key={k} className="badge small-badge">{KIND[k]}</span>)}
                  </td>
                  <td className="muted small">{when(nb.updatedAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
