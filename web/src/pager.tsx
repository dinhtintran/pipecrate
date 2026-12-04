/** Pages for long lists and tables: a pager under the table and a hook that cuts rows into
 * pages. Lists loaded whole are cut in the browser; the run history asks the server for one
 * page at a time and uses the same pager. */
import { CaretLeft, CaretRight } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { Select } from "./Select";

export const PAGE_SIZES = [10, 25, 50, 100];

/** A page size remembered in this browser, per list. */
export function usePageSize(key: string, initial: number, sizes = PAGE_SIZES) {
  const storage = `pipecrate.pageSize.${key}`;
  const [size, setSize] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(storage));
      return sizes.includes(saved) ? saved : initial;
    } catch { return initial; }
  });
  const set = (value: number) => {
    setSize(value);
    try { localStorage.setItem(storage, String(value)); } catch { /* private mode */ }
  };
  return [size, set] as const;
}

/** One page of `rows`. The page goes back to the first when `reset` changes (new filters). */
export function usePaged<T>(rows: T[], key: string, reset = "", initial = 25,
                            sizes = PAGE_SIZES) {
  const [size, setSize] = usePageSize(key, initial, sizes);
  const [page, setPage] = useState(0);
  useEffect(() => setPage(0), [reset, size]);
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const current = Math.min(page, pages - 1); // fewer rows than before: stay in range
  return {
    items: rows.slice(current * size, current * size + size),
    offset: current * size,
    pager: { page: current, size, total: rows.length, sizes, onPage: setPage, onSize: setSize },
  };
}

export interface PagerProps {
  page: number;
  size: number;
  total: number;
  sizes?: number[];
  onPage: (page: number) => void;
  onSize: (size: number) => void;
  /** What is counted, e.g. "runs". */
  noun?: string;
  busy?: boolean;
}

/** Page numbers to show: the first, the last and the ones around the current page. */
function numbers(page: number, pages: number): (number | "gap")[] {
  const wanted = new Set([0, pages - 1, page - 1, page, page + 1]);
  if (page <= 2) [1, 2, 3].forEach((n) => wanted.add(n));
  if (page >= pages - 3) [pages - 2, pages - 3, pages - 4].forEach((n) => wanted.add(n));
  const list = [...wanted].filter((n) => n >= 0 && n < pages).sort((a, b) => a - b);
  const out: (number | "gap")[] = [];
  list.forEach((n, i) => {
    if (i > 0 && n - list[i - 1] > 1) out.push("gap");
    out.push(n);
  });
  return out;
}

export function Pager({ page, size, total, sizes = PAGE_SIZES, onPage, onSize, noun = "rows",
                        busy }: PagerProps) {
  if (total <= sizes[0]) return null; // one short page: nothing to page through
  const pages = Math.max(1, Math.ceil(total / size));
  const from = total ? page * size + 1 : 0;
  const to = Math.min(total, (page + 1) * size);
  return (
    <nav className="pager" aria-label="Pages" aria-busy={busy}>
      <span className="pager-range">
        <strong>{from.toLocaleString()}–{to.toLocaleString()}</strong> of{" "}
        {total.toLocaleString()} {noun}
      </span>
      <label className="pager-size">
        <span>Per page</span>
        <Select value={String(size)} onChange={(v) => onSize(Number(v))} ariaLabel="Rows per page"
                options={sizes.map((n) => ({ value: String(n), label: String(n) }))} />
      </label>
      <div className="pager-pages">
        <button type="button" className="pager-btn" disabled={page === 0}
                onClick={() => onPage(page - 1)} aria-label="Previous page" title="Previous page">
          <CaretLeft size={14} weight="bold" aria-hidden /></button>
        {numbers(page, pages).map((n, i) => n === "gap"
          ? <span key={`gap-${i}`} className="pager-gap" aria-hidden>…</span>
          : (
            <button type="button" key={n} className={`pager-btn${n === page ? " on" : ""}`}
                    aria-current={n === page ? "page" : undefined}
                    aria-label={`Page ${n + 1}`} onClick={() => onPage(n)}>{n + 1}</button>
          ))}
        <button type="button" className="pager-btn" disabled={page >= pages - 1}
                onClick={() => onPage(page + 1)} aria-label="Next page" title="Next page">
          <CaretRight size={14} weight="bold" aria-hidden /></button>
      </div>
    </nav>
  );
}
