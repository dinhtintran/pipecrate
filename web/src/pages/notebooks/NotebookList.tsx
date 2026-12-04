import { Plus } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api, message, type NotebookSummary } from "../../api";
import { absolute, go, when } from "../../components";
import { matches, SearchBox, Toolbar } from "../../listing";
import { Pager, usePaged } from "../../pager";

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
      go(`/notebooks/${nb.id}`);
    } catch (e) {
      setError(message(e));
      setCreating(false);
    }
  }

  const newButton = (
    <button className="primary" disabled={creating} onClick={create}>
      {creating ? "Creating…" : <><Plus size={15} weight="bold" aria-hidden />New notebook</>}</button>
  );
  const [query, setQuery] = useState("");
  const visible = (rows ?? []).filter((nb) => matches(query, nb.name));
  const { items, pager } = usePaged(visible, "notebooks", query);
  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>Notebooks</h1>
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
        <>
          <Toolbar active={!!query} onClear={() => setQuery("")}>
            <SearchBox value={query} onChange={setQuery} placeholder="Search notebooks by name" />
          </Toolbar>
          <div className="list-table">
            <table className="table">
              <thead><tr><th>Name</th><th className="hide-sm">Cells</th><th>Changed</th></tr></thead>
              <tbody>
                {items.map((nb) => (
                  <tr key={nb.id} className="clickable" onClick={() => go(`/notebooks/${nb.id}`)}>
                    <td><a className="name" href={`/notebooks/${nb.id}`}>{nb.name}</a></td>
                    <td className="hide-sm">
                      <span className="tags">
                        <span className="tag">{nb.cellCount} cell{nb.cellCount === 1 ? "" : "s"}</span>
                        {nb.kinds.map((k) => <span key={k} className="tag">{KIND[k]}</span>)}
                      </span>
                    </td>
                    <td title={absolute(nb.updatedAt)}>{when(nb.updatedAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {visible.length === 0 && <p className="list-empty">No notebooks match “{query}”.</p>}
            <Pager {...pager} noun="notebooks" />
          </div>
        </>
      )}
    </div>
  );
}
