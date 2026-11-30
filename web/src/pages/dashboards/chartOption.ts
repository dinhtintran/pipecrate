// Turns a tile's query result into chart data, then into an ECharts option.
// Rules (dataviz method): categorical hues in a fixed order, at most 8 series (the rest fold
// into "Other"), one value axis, thin marks, recessive grid, a legend from two series up,
// and a table view next to every chart (some light-mode hues are below 3:1 contrast).
import type { Measure, SqlColumn, TileData, TileSource, Viz } from "../../api";

/** The validated categorical palette, light and dark steps of the same eight hues. */
const PALETTE = {
  light: ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"],
  dark: ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"],
};
const MAX_SERIES = 8;
const MAX_SLICES = 6;
const NUMERIC = /^(tinyint|smallint|integer|bigint|real|double|decimal)/;
const TIME = /^(date|timestamp)/;

export interface Shaped { x: string[]; series: { name: string; values: (number | null)[] }[] }

const AGG_LABEL: Record<Measure["agg"], string> = {
  sum: "Sum of", avg: "Average", min: "Min", max: "Max", count: "Count",
  count_distinct: "Distinct",
};

export function measureName(m: Measure): string {
  return m.agg === "count" ? "count" : `${m.agg}_${m.column}`;
}

export function measureLabel(m: Measure): string {
  return m.agg === "count" ? "Count" : `${AGG_LABEL[m.agg]} ${m.column}`;
}

export const toNumber = (v: unknown): number | null => {
  if (v === null || v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
};

export function formatValue(v: number | null, format: Viz["format"] = "number"): string {
  if (v === null) return "—";
  if (format === "percent") return `${(v * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
  return v.toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) < 100 ? 2 : 0 });
}

export function compactValue(v: number, format: Viz["format"] = "number"): string {
  if (format === "percent") return `${Math.round(v * 100)}%`;
  return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(v);
}

/** A label for an x value: dates by the grouping, everything else as text. */
function label(value: unknown, column: SqlColumn | undefined, bucket: TileSource["bucket"]): string {
  if (value === null || value === undefined) return "(empty)";
  if (!column || !TIME.test(column.type)) return String(value);
  const date = new Date(String(value).replace(" ", "T"));
  if (Number.isNaN(date.getTime())) return String(value);
  const opts: Intl.DateTimeFormatOptions = bucket === "year" ? { year: "numeric" }
    : bucket === "month" || bucket === "quarter" ? { month: "short", year: "numeric" }
    : { day: "numeric", month: "short" };
  return date.toLocaleDateString(undefined, { ...opts, timeZone: "UTC" });
}

/** x categories and series from a result: a series column pivots one measure; otherwise
 * every measure is a series. SQL tiles use the first column as x and the numeric rest. */
export function shape(data: TileData, source: TileSource): Shaped {
  const names = data.columns.map((c) => c.name);
  const table = source.mode === "table";
  const xi = table && source.x ? names.indexOf(source.x) : 0;
  const si = table && source.series ? names.indexOf(source.series) : -1;
  const measures = table
    ? (source.measures ?? []).map((m) => ({ i: names.indexOf(measureName(m)), name: measureLabel(m) }))
    : data.columns.map((c, i) => ({ i, name: c.name }))
      .filter(({ i }) => i !== xi && NUMERIC.test(data.columns[i].type));
  const x: string[] = [];
  const index = new Map<string, number>();
  for (const row of data.rows) {
    const key = label(row[xi], data.columns[xi], source.bucket);
    if (!index.has(key)) { index.set(key, x.length); x.push(key); }
  }
  if (si < 0) {
    return { x, series: measures.slice(0, MAX_SERIES).map(({ i, name }) => {
      const values: (number | null)[] = x.map(() => null);
      for (const row of data.rows) values[index.get(label(row[xi], data.columns[xi], source.bucket))!] = toNumber(row[i]);
      return { name, values };
    }) };
  }
  // Pivot: one series per value of the series column, biggest totals first; the tail folds.
  const mi = measures[0]?.i ?? -1;
  const groups = new Map<string, (number | null)[]>();
  for (const row of data.rows) {
    const key = row[si] === null ? "(empty)" : String(row[si]);
    if (!groups.has(key)) groups.set(key, x.map(() => null));
    const at = index.get(label(row[xi], data.columns[xi], source.bucket))!;
    groups.get(key)![at] = (groups.get(key)![at] ?? 0) + (toNumber(row[mi]) ?? 0);
  }
  const total = (v: (number | null)[]) => v.reduce<number>((n, y) => n + (y ?? 0), 0);
  const ranked = [...groups.entries()].sort((a, b) => total(b[1]) - total(a[1]));
  const kept = ranked.length > MAX_SERIES ? ranked.slice(0, MAX_SERIES - 1) : ranked;
  const series = kept.map(([name, values]) => ({ name, values }));
  if (ranked.length > MAX_SERIES) {
    const other = x.map((_, k) => ranked.slice(MAX_SERIES - 1)
      .reduce<number>((n, [, v]) => n + (v[k] ?? 0), 0));
    series.push({ name: "Other", values: other });
  }
  return { x, series };
}

export interface Theme { dark: boolean; text: string; muted: string; grid: string; surface: string; font: string }

export function readTheme(): Theme {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return { dark: window.matchMedia("(prefers-color-scheme: dark)").matches, text: v("--text-2"),
           muted: v("--muted"), grid: v("--border"), surface: v("--surface"), font: v("--sans") };
}

export function chartOption(shaped: Shaped, viz: Viz, theme: Theme): Record<string, unknown> {
  const colors = theme.dark ? PALETTE.dark : PALETTE.light;
  const fmt = (v: unknown) => formatValue(toNumber(v), viz.format);
  const base = { color: colors, animationDuration: 300,
                 textStyle: { fontFamily: theme.font, color: theme.text, fontSize: 12 } };
  const tooltip = { confine: true, backgroundColor: theme.surface, borderColor: theme.grid,
                    textStyle: { color: theme.text, fontSize: 12 }, valueFormatter: fmt };
  if (viz.type === "pie") {
    const values = shaped.series[0]?.values ?? [];
    const slices = shaped.x.map((name, i) => ({ name, value: values[i] ?? 0 }))
      .filter((s) => s.value > 0).sort((a, b) => b.value - a.value);
    const kept = slices.length > MAX_SLICES ? [...slices.slice(0, MAX_SLICES - 1), {
      name: "Other", value: slices.slice(MAX_SLICES - 1).reduce((n, s) => n + s.value, 0) }] : slices;
    // Slices are named in a legend under the ring (with their share): outside labels get
    // cut off in narrow tiles, and a label that does not fit must not be clipped.
    const sum = kept.reduce((n, sl) => n + sl.value, 0) || 1;
    const share = new Map(kept.map((sl) => [sl.name, sl.value / sum]));
    return { ...base, tooltip: { ...tooltip, trigger: "item" },
      legend: { bottom: 0, left: "center", icon: "circle", itemWidth: 8, itemHeight: 8,
                textStyle: { color: theme.text },
                formatter: (name: string) => `${name}  ${((share.get(name) ?? 0) * 100)
                  .toLocaleString(undefined, { maximumFractionDigits: 1 })}%` },
      series: [{
        type: "pie", radius: ["44%", "70%"], center: ["50%", "44%"], data: kept,
        itemStyle: { borderColor: theme.surface, borderWidth: 2, borderRadius: 4 },
        label: { show: false }, emphasis: { scale: false },
      }] };
  }
  const many = shaped.series.length >= 2;
  const stacked = !!viz.stacked && many;
  // In a stack a missing value means nothing was there: count it as 0 so layers stay whole.
  const values = (v: (number | null)[]) => (stacked ? v.map((y) => y ?? 0) : v);
  const series = shaped.series.map((s, k) => viz.type === "bar" ? {
    type: "bar", name: s.name, data: values(s.values), barMaxWidth: 24, barGap: "12%",
    stack: stacked ? "total" : undefined,
    // Data-end rounded, square at the baseline; a 2px surface gap between touching marks.
    itemStyle: { borderRadius: !stacked || k === shaped.series.length - 1 ? [4, 4, 0, 0] : 0,
                 borderColor: theme.surface, borderWidth: stacked ? 1 : 0 },
  } : {
    type: "line", name: s.name, data: values(s.values), showSymbol: shaped.x.length <= 1, symbolSize: 8,
    connectNulls: false, stack: stacked && viz.type === "area" ? "total" : undefined,
    lineStyle: { width: 2, cap: "round", join: "round" },
    itemStyle: { borderColor: theme.surface, borderWidth: 2 },
    areaStyle: viz.type === "area" ? { opacity: 0.1 } : undefined,
    emphasis: { focus: "series" },
  });
  return {
    ...base,
    grid: { left: 4, right: 12, top: many ? 36 : 12, bottom: 4, containLabel: true },
    legend: many ? { top: 0, left: 0, icon: "roundRect", itemWidth: 10, itemHeight: 10,
                     textStyle: { color: theme.text } } : undefined,
    tooltip: { ...tooltip, trigger: "axis",
               axisPointer: { type: viz.type === "bar" ? "shadow" : "line",
                              lineStyle: { color: theme.muted }, shadowStyle: { opacity: 0.06 } } },
    xAxis: { type: "category", data: shaped.x, boundaryGap: viz.type === "bar",
             axisLine: { lineStyle: { color: theme.grid } }, axisTick: { show: false },
             axisLabel: { color: theme.muted, hideOverlap: true } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: theme.grid, width: 1 } },
             axisLabel: { color: theme.muted, formatter: (v: number) => compactValue(v, viz.format) } },
    series,
  };
}
