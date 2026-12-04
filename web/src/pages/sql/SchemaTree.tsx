import {
  ArrowClockwise, CaretRight, Database, Eye, MagnifyingGlass, Plus, Table,
} from "@phosphor-icons/react";
import { useState } from "react";
import type { SqlSchemaTree } from "../../api";

/** A short mark for a column's type, so numbers, text and dates stand apart at a glance. */
function typeMark(type: string): { mark: string; kind: string } {
  const t = type.toLowerCase();
  if (/^(tinyint|smallint|integer|int|bigint|real|double|decimal|numeric)/.test(t))
    return { mark: "123", kind: "num" };
  if (/^(varchar|char|string|uuid|json)/.test(t)) return { mark: "abc", kind: "text" };
  if (/^(date|time|timestamp|interval)/.test(t)) return { mark: "date", kind: "date" };
  if (t.startsWith("boolean")) return { mark: "t/f", kind: "bool" };
  return { mark: "{ }", kind: "other" };
}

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
  const tableCount = tree?.schemas.reduce((n, s) => n + s.tables.length, 0) ?? 0;

  return (
    <aside className="card explorer" aria-label="Tables">
      <div className="explorer-head">
        <h3>Explorer</h3>
        <button className="icon-btn" title="Reload tables" aria-label="Reload tables"
                onClick={onReload}><ArrowClockwise size={15} aria-hidden /></button>
      </div>
      <label className="explorer-search">
        <MagnifyingGlass size={14} aria-hidden />
        <input placeholder="Filter tables" value={filter} aria-label="Filter tables"
               onChange={(e) => setFilter(e.target.value)} />
      </label>
      <div className="explorer-body">
        {error && <p className="small error-text pad-x">{error}</p>}
        {!tree && !error && (
          <div className="explorer-skeleton" aria-label="Loading tables">
            {[70, 52, 64, 46, 58].map((w, i) => <span key={i} style={{ width: `${w}%` }} />)}
          </div>
        )}
        {tree && tree.schemas.length === 0 && (
          <p className="muted small pad-x">No tables yet. Run a connection into the Lakehouse
            destination, then reload.</p>
        )}
        <ul className="tree" role="tree">
          {tree?.schemas.map((s) => {
            const tables = s.tables.filter((t) => !filter || match(t.name));
            if (filter && tables.length === 0) return null;
            const schemaOpen = filter ? true : open[s.name] ?? true;
            return (
              <li key={s.name} role="treeitem" aria-expanded={schemaOpen}>
                <button className="tree-node schema" onClick={() => toggle(s.name)}>
                  <CaretRight size={11} weight="bold" className="caret" aria-hidden />
                  <Database size={15} className="tree-icon" aria-hidden />
                  <span className="tree-name">{s.name}</span>
                  <span className="tree-count">{s.tables.length}</span>
                </button>
                {schemaOpen && (
                  <ul role="group">
                    {tables.map((t) => {
                      const key = `${s.name}.${t.name}`;
                      const tableOpen = !!open[key];
                      return (
                        <li key={key} role="treeitem" aria-expanded={tableOpen}>
                          <div className="tree-row">
                            <button className="tree-node" onClick={() => toggle(key)}
                                    title={`${key} · ${t.columns.length} columns`}>
                              <CaretRight size={11} weight="bold" className="caret" aria-hidden />
                              <Table size={15} className="tree-icon tbl" aria-hidden />
                              <span className="tree-name mono">{t.name}</span>
                            </button>
                            <span className="tree-actions">
                              <button className="icon-btn" title="Insert the table name"
                                      aria-label={`Insert ${key}`}
                                      onClick={() => onInsert(`${quoteIdent(s.name)}.${quoteIdent(t.name)}`)}>
                                <Plus size={13} aria-hidden /></button>
                              <button className="icon-btn" title="Show the first 100 rows"
                                      aria-label={`Preview ${key}`}
                                      onClick={() => onPreview(s.name, t.name)}>
                                <Eye size={14} aria-hidden /></button>
                            </span>
                          </div>
                          {tableOpen && (
                            <ul className="columns" role="group">
                              {t.columns.map((c) => {
                                const { mark, kind } = typeMark(c.type);
                                return (
                                  <li key={c.name} role="treeitem">
                                    <button className="tree-node column" title={`Insert ${c.name} (${c.type})`}
                                            onClick={() => onInsert(quoteIdent(c.name))}>
                                      <span className={`type-mark ${kind}`} aria-hidden>{mark}</span>
                                      <span className="tree-name mono">{c.name}</span>
                                      <span className="tree-type">{c.type}</span>
                                    </button>
                                  </li>
                                );
                              })}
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
        {tree?.truncated && <p className="muted small pad-x">Only the first 20,000 columns are
          listed.</p>}
      </div>
      {tree && tree.schemas.length > 0 && (
        <div className="explorer-foot">
          {tableCount} table{tableCount === 1 ? "" : "s"} in {tree.schemas.length} schema
          {tree.schemas.length === 1 ? "" : "s"}
        </div>
      )}
    </aside>
  );
}

/** Quote an identifier only when it needs it. */
export function quoteIdent(name: string): string {
  return /^[a-z_][a-z0-9_]*$/.test(name) ? name : `"${name.replace(/"/g, '""')}"`;
}
