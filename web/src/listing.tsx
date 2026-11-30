import { CaretDown, CaretUp, CaretUpDown, MagnifyingGlass } from "@phosphor-icons/react";
import { type ReactNode, useMemo, useState } from "react";
import { type ChipStatus, StatusChip } from "./components";

/** Search box, filter dropdowns and "Clear all" above a list. */
export function Toolbar({ children, onClear, active }: {
  children: ReactNode; onClear: () => void; active: boolean;
}) {
  return (
    <div className="toolbar" role="search">
      {children}
      <button type="button" className="ghost" disabled={!active} onClick={onClear}>Clear all</button>
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder }: {
  value: string; onChange: (v: string) => void; placeholder: string;
}) {
  return (
    <label className="search">
      <input type="search" value={value} placeholder={placeholder} aria-label={placeholder}
             onChange={(e) => onChange(e.target.value)} />
      <MagnifyingGlass size={16} aria-hidden />
    </label>
  );
}

export function FilterSelect({ label, value, options, onChange }: {
  label: string; value: string; options: { value: string; label: string }[];
  onChange: (v: string) => void;
}) {
  return (
    <select className={`filter${value ? " set" : ""}`} value={value} aria-label={label}
            onChange={(e) => onChange(e.target.value)}>
      <option value="">{label}</option>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

/** Status chips with counts; clicking one filters the list, clicking it again clears it. */
export function StatusFilter({ order, counts, value, onChange }: {
  order: ChipStatus[]; counts: Partial<Record<ChipStatus, number>>; value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="status-filter" role="group" aria-label="Filter by status">
      {order.map((status) => (
        <button type="button" key={status} aria-pressed={value === status}
                className={value === status ? "on" : ""}
                onClick={() => onChange(value === status ? "" : status)}>
          <StatusChip status={status} count={counts[status] || undefined} />
        </button>
      ))}
    </div>
  );
}

export type Sort = { key: string; dir: 1 | -1 };

export function SortHeader({ label, field, sort, onSort, className }: {
  label: string; field: string; sort: Sort; onSort: (s: Sort) => void; className?: string;
}) {
  const on = sort.key === field;
  const Arrow = !on ? CaretUpDown : sort.dir === 1 ? CaretUp : CaretDown;
  return (
    <th className={className} aria-sort={on ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button type="button" className="sort" onClick={() => onSort({ key: field,
                                                                     dir: on ? (-sort.dir as 1 | -1) : 1 })}>
        {label}<Arrow size={12} weight="bold" aria-hidden />
      </button>
    </th>
  );
}

/** Sorts rows by the value `pick` returns for the current key; empty values go last. */
export function useSorted<T>(rows: T[], initial: Sort,
                             pick: (row: T, key: string) => string | number | null) {
  const [sort, setSort] = useState<Sort>(initial);
  const sorted = useMemo(() => [...rows].sort((a, b) => {
    const x = pick(a, sort.key), y = pick(b, sort.key);
    if (x === y) return 0;
    if (x === null || x === "") return 1;
    if (y === null || y === "") return -1;
    return (x < y ? -1 : 1) * sort.dir;
  }), [rows, sort, pick]);
  return { sorted, sort, setSort };
}

/** Case-insensitive "does any of these contain the query". */
export function matches(query: string, ...values: (string | null | undefined)[]): boolean {
  const q = query.trim().toLowerCase();
  return !q || values.some((v) => v?.toLowerCase().includes(q));
}

export function count<T>(rows: T[], key: (row: T) => string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const row of rows) out[key(row)] = (out[key(row)] ?? 0) + 1;
  return out;
}
