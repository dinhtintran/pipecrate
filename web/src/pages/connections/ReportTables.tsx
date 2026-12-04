import { useMemo, useState } from "react";
import type { DiscoveredTable, ReportField, SyncMode } from "../../api";
import { Select } from "../../Select";

/** What the editor keeps per report: Replace or Upsert, the first day to load, and the
 * fields of a custom report (date is always added as the first dimension). */
export type ReportPick = {
  selected: boolean; mode: SyncMode; startDate: string;
  custom?: { dimensions: string[]; metrics: string[] };
};

const NAME = /^[a-z][a-z0-9_]{0,62}$/;
const MAX_DIMENSIONS = 8; // besides date
const MAX_METRICS = 10;

/** Reports of a report source (GA4): ready-made ones from discovery, custom ones the
 * user builds from the property's dimensions and metrics. */
export function ReportTables({ tables, customs, picks, fields, defaultStart, update, add, remove,
                               canMerge }: {
  tables: DiscoveredTable[];
  customs: string[];
  picks: Record<string, ReportPick>;
  fields: { dimensions: ReportField[]; metrics: ReportField[] };
  defaultStart?: string;
  canMerge: boolean;
  update: (name: string, patch: Partial<ReportPick>) => void;
  add: (name: string, dimensions: string[], metrics: string[]) => void;
  remove: (name: string) => void;
}) {
  const [building, setBuilding] = useState(false);
  const today = new Date().toISOString().slice(0, 10);
  const label = (list: ReportField[], name: string) =>
    list.find((f) => f.name === name)?.label ?? name;

  const rows = [
    ...tables.map((t) => ({
      name: t.name, custom: false,
      detail: t.columns.filter((c) => t.primaryKey.includes(c.name) && c.name !== "date")
        .map((c) => c.name).join(", ") || "by day",
      measures: t.columns.length - t.primaryKey.length,
    })),
    ...customs.map((name) => ({
      name, custom: true,
      detail: (picks[name]?.custom?.dimensions ?? []).map((d) => label(fields.dimensions, d))
        .join(", ") || "by day",
      measures: picks[name]?.custom?.metrics.length ?? 0,
    })),
  ];

  return (
    <>
      <table className="table sync-table report-table">
        <thead>
          <tr>
            <th className="check-col" />
            <th>Report</th><th>How to sync</th><th>Load from</th><th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const p = picks[r.name];
            if (!p) return null;
            return (
              <tr key={r.name} className={p.selected ? "" : "dim"}>
                <td className="check-col">
                  <input type="checkbox" checked={p.selected} aria-label={`Sync ${r.name}`}
                         onChange={(e) => update(r.name, { selected: e.target.checked })} />
                </td>
                <td>
                  <strong>{r.name}</strong>
                  {r.custom && <span className="chip chip-info report-badge">Custom</span>}
                  <span className="muted small block">
                    {r.detail} · {r.measures} metric{r.measures === 1 ? "" : "s"}
                  </span>
                </td>
                <td>
                  <Select value={p.mode} disabled={!p.selected} ariaLabel={`Mode for ${r.name}`}
                          onChange={(v) => update(r.name, { mode: v as SyncMode })}
                          options={[{ value: "merge", label: "Upsert by day", disabled: !canMerge },
                                    { value: "full", label: "Replace" }]} />
                </td>
                <td>
                  <input type="date" className="date-input" value={p.startDate} max={today}
                         disabled={!p.selected} aria-label={`Load ${r.name} from`}
                         onChange={(e) => update(r.name, { startDate: e.target.value })} />
                  {!p.startDate && defaultStart && (
                    <span className="muted small block">Default: {defaultStart}</span>
                  )}
                </td>
                <td className="row-actions">
                  {r.custom && (
                    <button type="button" className="link" onClick={() => remove(r.name)}>
                      Remove</button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="pad report-add">
        {building ? (
          <CustomReport fields={fields} taken={rows.map((r) => r.name)}
                        onCancel={() => setBuilding(false)}
                        onAdd={(name, dims, metrics) => { add(name, dims, metrics); setBuilding(false); }} />
        ) : (
          <button type="button" onClick={() => setBuilding(true)}>Add custom report</button>
        )}
      </div>
    </>
  );
}

function CustomReport({ fields, taken, onAdd, onCancel }: {
  fields: { dimensions: ReportField[]; metrics: ReportField[] };
  taken: string[];
  onAdd: (name: string, dimensions: string[], metrics: string[]) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [dimensions, setDimensions] = useState<string[]>([]);
  const [metrics, setMetrics] = useState<string[]>([]);
  const nameError = !name ? "" : !NAME.test(name) ? "Lowercase letters, digits and _, starting with a letter."
    : taken.includes(name) ? "A report already has this name." : "";
  const ready = name && !nameError && metrics.length > 0;

  return (
    <div className="custom-report">
      <div className="row between">
        <h4>Custom report</h4>
        <span className="muted small">Rows are per day: <code>date</code> is always included.</span>
      </div>
      <label>
        <span>Table name</span>
        <input value={name} placeholder="item_sales" maxLength={63}
               onChange={(e) => setName(e.target.value.toLowerCase())} />
        {nameError && <span className="field-error">{nameError}</span>}
      </label>
      <div className="field-pickers">
        <FieldList title="Dimensions" hint={`Up to ${MAX_DIMENSIONS}, besides date`}
                   items={fields.dimensions.filter((f) => f.name !== "date")}
                   chosen={dimensions} max={MAX_DIMENSIONS} onChange={setDimensions} />
        <FieldList title="Metrics" hint={`1 to ${MAX_METRICS}`} items={fields.metrics}
                   chosen={metrics} max={MAX_METRICS} onChange={setMetrics} />
      </div>
      <p className="muted small">
        GA4 checks on save that these dimensions and metrics can be reported together.
      </p>
      <div className="row">
        <button type="button" className="primary" disabled={!ready}
                onClick={() => onAdd(name, dimensions, metrics)}>Add report</button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

function FieldList({ title, hint, items, chosen, max, onChange }: {
  title: string; hint: string; items: ReportField[]; chosen: string[]; max: number;
  onChange: (next: string[]) => void;
}) {
  const [filter, setFilter] = useState("");
  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return items.filter((f) => !q || f.label.toLowerCase().includes(q)
      || f.name.toLowerCase().includes(q) || f.category.toLowerCase().includes(q)).slice(0, 300);
  }, [items, filter]);
  const full = chosen.length >= max;

  return (
    <fieldset className="field-list">
      <legend>{title} <span className="muted small">{chosen.length} chosen · {hint}</span></legend>
      {chosen.length > 0 && (
        <div className="chips">
          {chosen.map((n) => (
            <button type="button" key={n} className="chip chip-info"
                    onClick={() => onChange(chosen.filter((c) => c !== n))}
                    aria-label={`Remove ${n}`}>
              {items.find((f) => f.name === n)?.label ?? n} ×
            </button>
          ))}
        </div>
      )}
      <input placeholder={`Search ${title.toLowerCase()}`} value={filter}
             onChange={(e) => setFilter(e.target.value)} aria-label={`Search ${title}`} />
      <ul>
        {shown.map((f) => {
          const on = chosen.includes(f.name);
          return (
            <li key={f.name}>
              <label className={full && !on ? "dim" : ""}>
                <input type="checkbox" checked={on} disabled={full && !on}
                       onChange={() => onChange(on ? chosen.filter((c) => c !== f.name)
                         : [...chosen, f.name])} />
                <span>{f.label}</span>
                <span className="muted small">{f.category}</span>
              </label>
            </li>
          );
        })}
        {shown.length === 0 && <li className="muted small">No match.</li>}
      </ul>
    </fieldset>
  );
}
