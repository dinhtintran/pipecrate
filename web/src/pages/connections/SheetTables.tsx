import type { DiscoveredTable, SyncMode } from "../../api";

export type Values = "text" | "auto_dmy" | "auto_mdy";
export type Pick = {
  selected: boolean; mode: SyncMode; cursor: string | null;
  // Spreadsheet-like tables: Update by key, where the header is, and how values are typed.
  key: string | null; startCell: string; values: Values;
};
export const VALUES: { id: Values; label: string }[] = [
  { id: "text", label: "Text as is" },
  { id: "auto_dmy", label: "Detect · 31/12" },
  { id: "auto_mdy", label: "Detect · 12/31" },
];

/** Tabs of a spreadsheet-like source: Replace or Update by key, where the header is, and
 * how values are typed. */
export function SheetTables({ tables, picks, update, allSelected, canMerge }: {
  tables: DiscoveredTable[]; picks: Record<string, Pick>; allSelected: boolean;
  canMerge: boolean;
  update: (table: string, patch: Partial<Pick>) => void;
}) {
  return (
    <table className="table sync-table sheet-table">
      <thead>
        <tr>
          <th className="check-col">
            <input type="checkbox" checked={allSelected} aria-label="Select all"
                   onChange={(e) => tables.forEach((t) => update(t.name, { selected: e.target.checked }))} />
          </th>
          <th>Tab</th><th>How to sync</th><th>Key column</th><th>Start cell</th><th>Values</th>
        </tr>
      </thead>
      <tbody>
        {tables.map((t) => {
          const p = picks[t.name];
          if (!p) return null;
          return (
            <tr key={t.name} className={p.selected ? "" : "dim"}>
              <td className="check-col">
                <input type="checkbox" checked={p.selected} aria-label={`Sync ${t.title ?? t.name}`}
                       onChange={(e) => update(t.name, { selected: e.target.checked })} />
              </td>
              <td>
                <strong>{t.title ?? t.name}</strong>
                <span className="muted small block">
                  {t.title && t.title !== t.name ? <>table <code>{t.name}</code> · </> : null}
                  {t.columns.length} columns
                </span>
                {t.problem && <span className="small error-text block">{t.problem}</span>}
              </td>
              <td>
                <select value={p.mode} disabled={!p.selected} aria-label={`Mode for ${t.name}`}
                        onChange={(e) => update(t.name, { mode: e.target.value as SyncMode })}>
                  <option value="full">Replace</option>
                  {t.supportedModes?.includes("merge") && (
                    <option value="merge" disabled={!canMerge}>Update by key</option>
                  )}
                </select>
              </td>
              <td>
                {p.mode !== "merge" ? <span className="muted small">Not needed</span> : (
                  <select value={p.key ?? ""} disabled={!p.selected} aria-label={`Key for ${t.name}`}
                          onChange={(e) => update(t.name, { key: e.target.value || null })}>
                    <option value="">Choose a column</option>
                    {t.columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                  </select>
                )}
              </td>
              <td>
                <input className="mono cell-input" value={p.startCell} maxLength={10}
                       disabled={!p.selected} aria-label={`Start cell for ${t.name}`}
                       onChange={(e) => update(t.name, { startCell: e.target.value.toUpperCase() })} />
              </td>
              <td>
                <select value={p.values} disabled={!p.selected} aria-label={`Values of ${t.name}`}
                        onChange={(e) => update(t.name, { values: e.target.value as Values })}>
                  {VALUES.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
                </select>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
