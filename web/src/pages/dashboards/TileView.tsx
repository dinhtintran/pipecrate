import { useEffect, useMemo, useRef, useState } from "react";
import type { TileData, TileSource, Viz } from "../../api";
import { ResultGrid } from "../sql/ResultGrid";
import {
  chartOption, formatValue, measureLabel, measureName, readTheme, shape, type Theme, toNumber,
} from "./chartOption";

/** The app's colors, read again when the system switches between light and dark. */
function useTheme(): Theme {
  const [theme, setTheme] = useState(readTheme);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setTheme(readTheme());
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return theme;
}

const NUMBER = /^(tinyint|smallint|integer|bigint|real|double|decimal)/;

function EChart({ option, label }: { option: Record<string, unknown>; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let disposed = false;
    let chart: { setOption: (o: unknown) => void; resize: () => void; dispose: () => void } | null = null;
    let observer: ResizeObserver | null = null;
    import("./echarts").then(({ default: echarts }) => {
      if (disposed || !ref.current) return;
      chart = echarts.init(ref.current, undefined, { renderer: "svg" });
      chart.setOption(option);
      observer = new ResizeObserver(() => chart?.resize());
      observer.observe(ref.current);
    });
    return () => {
      disposed = true;
      observer?.disconnect();
      chart?.dispose();
    };
  }, [option]);
  return <div ref={ref} className="chart-canvas" role="img" aria-label={label} />;
}

function Kpi({ data, source, viz }: { data: TileData; source: TileSource; viz: Viz }) {
  const names = data.columns.map((c) => c.name);
  const measure = source.mode === "table" ? source.measures?.[0] : undefined;
  const index = measure ? names.indexOf(measureName(measure))
    : data.columns.findIndex((c) => /^(tinyint|smallint|integer|bigint|real|double|decimal)/.test(c.type));
  const value = toNumber(data.rows[0]?.[Math.max(index, 0)]);
  return (
    <div className="kpi-figure">
      <span className="kpi-big" title={value === null ? undefined : String(value)}>
        {formatValue(value, viz.format)}</span>
      <span className="muted small">{measure ? measureLabel(measure) : names[Math.max(index, 0)]}</span>
    </div>
  );
}

/** Decimals arrive as text (exact); show them as numbers, right-aligned, in tile tables. */
function numeric(data: TileData): TileData {
  const cols = data.columns.map((c) => NUMBER.test(c.type));
  return { ...data, rows: data.rows.map((row) => row.map((v, i) => (cols[i] ? toNumber(v) ?? v : v))) };
}

/** What a tile shows once its data is in. `asTable` swaps a chart for its rows. */
export function TileContent({ data, source, viz, asTable }: {
  data: TileData | null; source: TileSource | null; viz: Viz; asTable?: boolean;
}) {
  const theme = useTheme();
  const shaped = useMemo(() => (data && source && ["bar", "line", "area", "pie"].includes(viz.type)
    ? shape(data, source) : null), [data, source, viz.type]);
  const option = useMemo(() => (shaped ? chartOption(shaped, viz, theme) : null),
                         [shaped, viz, theme]);
  if (viz.type === "text") {
    return (
      <div className="tile-note">
        {(viz.text ?? "").split(/\n{2,}/).filter(Boolean).map((p, i) => <p key={i}>{p}</p>)}
      </div>
    );
  }
  if (!data || !source) return null;
  if (data.rows.length === 0) return <p className="tile-empty">No rows to show.</p>;
  if (viz.type === "kpi") return <Kpi data={data} source={source} viz={viz} />;
  if (viz.type === "table" || asTable || !option) {
    return <div className="tile-grid"><ResultGrid result={numeric(data)} paged={false} /></div>;
  }
  if (!shaped?.series.length) return <p className="tile-empty">No numeric values to chart.</p>;
  return <EChart option={option} label={`${viz.type} chart`} />;
}
