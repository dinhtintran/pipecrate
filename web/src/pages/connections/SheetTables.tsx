import type { DiscoveredTable, SyncMode } from "../../api";
import { Select } from "../../Select";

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
                <Select value={p.mode} disabled={!p.selected} ariaLabel={`Mode for ${t.name}`}
                        onChange={(v) => update(t.name, { mode: v as SyncMode })}
                        options={[{ value: "full", label: "Replace" },
                                  ...(t.supportedModes?.includes("merge")
                                    ? [{ value: "merge", label: "Update by key", disabled: !canMerge }]
                                    : [])]} />
              </td>
              <td>
                {p.mode !== "merge" ? <span className="muted small">Not needed</span> : (
                  <Select value={p.key ?? ""} disabled={!p.selected} ariaLabel={`Key for ${t.name}`}
                          placeholder="Choose a column"
                          onChange={(v) => update(t.name, { key: v || null })}
                          options={t.columns.map((c) => ({ value: c.name, label: c.name }))} />
                )}
              </td>
              <td>
                <input className="mono cell-input" value={p.startCell} maxLength={10}
                       disabled={!p.selected} aria-label={`Start cell for ${t.name}`}
                       onChange={(e) => update(t.name, { startCell: e.target.value.toUpperCase() })} />
              </td>
              <td>
                <Select value={p.values} disabled={!p.selected} ariaLabel={`Values of ${t.name}`}
                        onChange={(v) => update(t.name, { values: v as Values })}
                        options={VALUES.map((v) => ({ value: v.id, label: v.label }))} />
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
