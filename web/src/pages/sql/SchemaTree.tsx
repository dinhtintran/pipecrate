import { useState } from "react";
import type { SqlSchemaTree } from "../../api";

/** Schemas, tables and columns of the lakehouse. */
export function SchemaTree({ tree, error, onPreview, onInsert, onReload }: {
  tree: SqlSchemaTree | null;
  error: string;
  onPreview: (schema: string, table: string) => void;
  onInsert: (text: string) => void;
  onReload: () => void;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [filter, setFilter] = useState("");
  const toggle = (key: string) => setOpen((o) => ({ ...o, [key]: !o[key] }));
  const match = (name: string) => name.toLowerCase().includes(filter.toLowerCase());

  return (
    <aside className="card sql-tree" aria-label="Tables">
      <div className="row between">
        <h3>Tables</h3>
        <button className="link small" onClick={onReload}>Refresh</button>
      </div>
      <input placeholder="Filter tables" value={filter} aria-label="Filter tables"
             onChange={(e) => setFilter(e.target.value)} />
      {error && <p className="small error-text">{error}</p>}
      {!tree && !error && <p className="muted small">Loading…</p>}
      {tree && tree.schemas.length === 0 && (
        <p className="muted small">No tables yet. Run a connection into the Lakehouse
          destination, then refresh.</p>
      )}
      <ul className="tree">
        {tree?.schemas.map((s) => {
          const tables = s.tables.filter((t) => !filter || match(t.name));
          if (filter && tables.length === 0) return null;
          const schemaOpen = open[s.name] ?? true;
          return (
            <li key={s.name}>
              <button className="tree-node" aria-expanded={schemaOpen}
                      onClick={() => toggle(s.name)}>
                <span className="caret" aria-hidden>{schemaOpen ? "▾" : "▸"}</span>
                <strong>{s.name}</strong>
                <span className="muted small">{s.tables.length}</span>
              </button>
              {schemaOpen && (
                <ul>
                  {tables.map((t) => {
                    const key = `${s.name}.${t.name}`;
                    return (
                      <li key={key}>
                        <div className="tree-row">
                          <button className="tree-node" aria-expanded={!!open[key]}
                                  onClick={() => toggle(key)}>
                            <span className="caret" aria-hidden>{open[key] ? "▾" : "▸"}</span>
                            <span className="mono">{t.name}</span>
                          </button>
                          <button className="link small" title="Show the first 100 rows"
                                  onClick={() => onPreview(s.name, t.name)}>Preview</button>
                        </div>
                        {open[key] && (
                          <ul className="columns">
                            {t.columns.map((c) => (
                              <li key={c.name}>
                                <button className="tree-node column" title="Insert into the query"
                                        onClick={() => onInsert(quoteIdent(c.name))}>
                                  <span className="mono">{c.name}</span>
                                  <span className="muted small">{c.type}</span>
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {tree?.truncated && <p className="muted small">Only the first 20,000 columns are listed.</p>}
    </aside>
  );
}

/** Quote an identifier only when it needs it. */
export function quoteIdent(name: string): string {
  return /^[a-z_][a-z0-9_]*$/.test(name) ? name : `"${name.replace(/"/g, '""')}"`;
}
