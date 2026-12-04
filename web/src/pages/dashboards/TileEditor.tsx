import {
  ChartBar, ChartLine, ChartLineUp, ChartPie, Hash, type Icon, Plus, Table, TextT, X,
} from "@phosphor-icons/react";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import {
  type Aggregate, api, ApiError, type Measure, message, type SqlColumn, type SqlSchemaTree,
  type TileData, type TileSource, type Viz, type VizType,
} from "../../api";
import { go } from "../../components";
import { CodeEditor } from "../../editor";
import { TileContent } from "./TileView";

const TYPES: { id: VizType; label: string; icon: Icon }[] = [
  { id: "bar", label: "Bar", icon: ChartBar }, { id: "line", label: "Line", icon: ChartLine },
  { id: "area", label: "Area", icon: ChartLineUp }, { id: "pie", label: "Pie", icon: ChartPie },
  { id: "kpi", label: "Number", icon: Hash }, { id: "table", label: "Table", icon: Table },
  { id: "text", label: "Text", icon: TextT },
];
const AGGS: { id: Aggregate; label: string }[] = [
  { id: "sum", label: "Sum" }, { id: "avg", label: "Average" }, { id: "min", label: "Minimum" },
  { id: "max", label: "Maximum" }, { id: "count", label: "Count rows" },
  { id: "count_distinct", label: "Count distinct" },
];
const BUCKETS = [["", "No grouping"], ["day", "Day"], ["week", "Week"], ["month", "Month"],
                 ["quarter", "Quarter"], ["year", "Year"]] as const;
const WIDTHS = [[3, "Quarter"], [4, "Third"], [6, "Half"], [8, "Two thirds"], [12, "Full width"]] as const;
const NUMERIC = /^(tinyint|smallint|integer|bigint|real|double|decimal)/;
const TIME = /^(date|timestamp)/;
const CHARTS: VizType[] = ["bar", "line", "area", "pie"];

/** Sensible first settings for a table: a date (or text) axis and a sum of a number. */
function guess(columns: SqlColumn[]): { x: string; measures: Measure[] } {
  const x = columns.find((c) => TIME.test(c.type)) ?? columns.find((c) => !NUMERIC.test(c.type));
  const num = columns.find((c) => NUMERIC.test(c.type) && c.name !== "id" && !c.name.endsWith("_id"));
  return { x: x?.name ?? "", measures: [num ? { agg: "sum", column: num.name } : { agg: "count" }] };
}

export function TileEditor({ dashboardId, tileId }: { dashboardId: number; tileId?: number }) {
  const [tree, setTree] = useState<SqlSchemaTree | null>(null);
  const [title, setTitle] = useState("");
  const [type, setType] = useState<VizType>("bar");
  const [mode, setMode] = useState<"table" | "sql">("table");
  const [target, setTarget] = useState("");
  const [x, setX] = useState("");
  const [bucket, setBucket] = useState("");
  const [series, setSeries] = useState("");
  const [measures, setMeasures] = useState<Measure[]>([]);
  const [sortDesc, setSortDesc] = useState(false);
  const [limit, setLimit] = useState(1000);
  const [sql, setSql] = useState("SELECT ");
  const [stacked, setStacked] = useState(false);
  const [format, setFormat] = useState<"number" | "percent">("number");
  const [text, setText] = useState("");
  const [width, setWidth] = useState(6);
  const [preview, setPreview] = useState<TileData | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.sqlSchema().then(setTree).catch((e) => setError(message(e)));
    if (!tileId) return;
    api.dashboard(dashboardId).then((d) => {
      const tile = d.tiles.find((t) => t.id === tileId);
      if (!tile) { setError("Tile not found."); return; }
      const s = tile.source;
      setTitle(tile.title); setType(tile.viz.type); setWidth(tile.width);
      setStacked(!!tile.viz.stacked); setFormat(tile.viz.format === "percent" ? "percent" : "number");
      setText(tile.viz.text ?? "");
      if (s?.mode === "sql") { setMode("sql"); setSql(s.sql ?? ""); }
      if (s?.mode === "table") {
        setTarget(`${s.schema}.${s.table}`); setX(s.x ?? ""); setBucket(s.bucket ?? "");
        setSeries(s.series ?? ""); setMeasures(s.measures ?? []); setSortDesc(s.sort === "value_desc");
        setLimit(s.limit ?? 1000);
      }
    }).catch((e) => setError(message(e)));
  }, [dashboardId, tileId]);

  const tables = useMemo(() => tree?.schemas.flatMap((s) => s.tables.map((t) => ({
    key: `${s.name}.${t.name}`, schema: s.name, ...t }))) ?? [], [tree]);
  const chosen = tables.find((t) => t.key === target);
  const columns = chosen?.columns ?? [];
  const xIsTime = TIME.test(columns.find((c) => c.name === x)?.type ?? "");
  const wantsX = CHARTS.includes(type) || type === "table";
  const wantsSeries = ["bar", "line", "area"].includes(type) || type === "table";
  const oneMeasure = type === "kpi" || type === "pie";

  function pickTable(key: string) {
    setTarget(key);
    const cols = tables.find((t) => t.key === key)?.columns ?? [];
    const g = guess(cols);
    setX(g.x); setSeries(""); setMeasures(g.measures);
    setBucket(TIME.test(cols.find((c) => c.name === g.x)?.type ?? "") ? "day" : "");
    if (!title) setTitle(key.split(".")[1].replace(/_/g, " "));
  }

  function pickType(next: VizType) {
    setType(next);
    if (next === "kpi" || next === "pie") setMeasures((m) => m.slice(0, 1).length ? m.slice(0, 1) : [{ agg: "count" }]);
    if (next === "pie" || next === "kpi") setSeries("");
    if (next === "pie") setSortDesc(true);
  }

  const source: TileSource | null = type === "text" ? null : mode === "sql" ? { mode: "sql", sql }
    : chosen ? {
      mode: "table", schema: chosen.schema, table: chosen.name, x: wantsX ? x || null : null,
      bucket: wantsX && xIsTime && bucket ? bucket as TileSource["bucket"] : null,
      series: wantsSeries ? series || null : null, measures,
      sort: sortDesc ? "value_desc" : "x", limit,
    } : null;
  const viz: Viz = { type, stacked, format, text };
  const problem = type === "text" ? (text.trim() ? "" : "Write the text to show.")
    : mode === "sql" ? (sql.trim().length > 7 ? "" : "Write a query.")
    : !chosen ? "Choose a table."
    : CHARTS.includes(type) && !x ? "Choose the column for the horizontal axis."
    : (CHARTS.includes(type) || type === "kpi") && !measures.length ? "Add a value to show."
    : measures.some((m) => m.agg !== "count" && !m.column) ? "Choose the column for each value."
    : "";

  const key = JSON.stringify({ source, viz: { ...viz, text: "" } });
  useEffect(() => {
    if (problem || !source) { setPreview(null); setPreviewError(""); return; }
    const timer = window.setTimeout(() => {
      api.previewTile(source, viz).then((d) => { setPreview(d); setPreviewError(""); })
        .catch((e) => { setPreview(null); setPreviewError(message(e)); });
    }, 500);
    return () => window.clearTimeout(timer);
  }, [key, problem]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { title, source, viz, width };
    try {
      if (tileId) await api.updateTile(dashboardId, tileId, body);
      else await api.addTile(dashboardId, body);
      go(`#/dashboards/${dashboardId}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : message(e));
      setBusy(false);
    }
  }

  const setMeasure = (i: number, patch: Partial<Measure>) =>
    setMeasures((all) => all.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  return (
    <div className="page wide">
      <header className="page-head">
        <a href={`#/dashboards/${dashboardId}`} className="back">← Dashboard</a>
        <h1>{tileId ? "Edit tile" : "Add tile"}</h1>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}
      <form className="tile-editor" onSubmit={save} noValidate>
        <div className="stack">
          <section className="card form">
            <div className="type-picker" role="radiogroup" aria-label="Tile type">
              {TYPES.map(({ id, label, icon: TypeIcon }) => (
                <button type="button" key={id} role="radio" aria-checked={type === id}
                        className={type === id ? "on" : ""} onClick={() => pickType(id)}>
                  <TypeIcon size={20} aria-hidden /><span>{label}</span></button>
              ))}
            </div>
            <label><span>Title</span>
              <input value={title} maxLength={120} placeholder="Revenue by month"
                     onChange={(e) => setTitle(e.target.value)} /></label>
          </section>

          {type === "text" ? (
            <section className="card form">
              <label><span>Text</span>
                <textarea className="plain-textarea" rows={6} value={text} maxLength={5000}
                          placeholder="Notes for people reading this dashboard. Blank lines start a new paragraph."
                          onChange={(e) => setText(e.target.value)} /></label>
            </section>
          ) : (
            <section className="card form">
              <div className="row between wrap">
                <h3>Data</h3>
                <div className="segmented" role="group" aria-label="Data from">
                  <button type="button" aria-pressed={mode === "table"} onClick={() => setMode("table")}>From a table</button>
                  <button type="button" aria-pressed={mode === "sql"} onClick={() => setMode("sql")}>SQL</button>
                </div>
              </div>
              {mode === "sql" ? (
                <div className="stack-sm"><span className="label-text">Query</span>
                  <div className="card editor-card tile-sql">
                    <CodeEditor language="sql" className="auto" value={sql} onChange={setSql}
                                schemaTree={tree} ariaLabel="Query" />
                  </div>
                  <span className="muted small">Read-only, like the SQL page. Charts use the first column
                    as the axis and the number columns as values.</span></div>
              ) : (
                <>
                  <label><span>Table</span>
                    <select value={target} onChange={(e) => pickTable(e.target.value)}>
                      <option value="" disabled>{tree ? "Choose a table" : "Loading tables…"}</option>
                      {tree?.schemas.map((s) => (
                        <optgroup key={s.name} label={s.name}>
                          {s.tables.map((t) => <option key={t.name} value={`${s.name}.${t.name}`}>{t.name}</option>)}
                        </optgroup>
                      ))}
                    </select></label>
                  {chosen && (
                    <>
                      <div className="fields">
                        {wantsX && (
                          <label><span>{type === "pie" ? "Slices" : type === "table" ? "Group by (optional)" : "Horizontal axis"}</span>
                            <select value={x} onChange={(e) => {
                              setX(e.target.value);
                              setBucket(TIME.test(columns.find((c) => c.name === e.target.value)?.type ?? "") ? "day" : "");
                            }}>
                              <option value="">{type === "table" ? "(show rows as they are)" : "Choose a column"}</option>
                              {columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                            </select></label>
                        )}
                        {wantsX && xIsTime && (
                          <label><span>Group dates by</span>
                            <select value={bucket} onChange={(e) => setBucket(e.target.value)}>
                              {BUCKETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                            </select></label>
                        )}
                        {wantsSeries && (
                          <label><span>Split by (optional)</span>
                            <select value={series} onChange={(e) => {
                              setSeries(e.target.value);
                              // A split shows one value per group.
                              if (e.target.value) setMeasures((all) => all.slice(0, 1));
                            }}>
                              <option value="">No split</option>
                              {columns.filter((c) => c.name !== x).map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                            </select></label>
                        )}
                      </div>
                      {!(type === "table" && !x) && (
                        <fieldset className="measures">
                          <legend>{oneMeasure ? "Value" : "Values"}</legend>
                          {measures.map((m, i) => (
                            <div className="row measure" key={i}>
                              <select className="auto" value={m.agg} aria-label="Calculation"
                                      onChange={(e) => setMeasure(i, { agg: e.target.value as Aggregate })}>
                                {AGGS.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                              </select>
                              {m.agg !== "count" && (
                                <select value={m.column ?? ""} aria-label="Column"
                                        onChange={(e) => setMeasure(i, { column: e.target.value })}>
                                  <option value="" disabled>Choose a column</option>
                                  {columns.filter((c) => m.agg === "count_distinct" || NUMERIC.test(c.type))
                                    .map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                                </select>
                              )}
                              <button type="button" className="icon-btn" aria-label="Remove value"
                                      onClick={() => setMeasures((all) => all.filter((_, j) => j !== i))}>
                                <X size={15} aria-hidden /></button>
                            </div>
                          ))}
                          {(!oneMeasure || measures.length === 0) && measures.length < 6 && !series && (
                            <button type="button" className="small-btn" onClick={() =>
                              setMeasures((all) => [...all, guess(columns).measures[0]])}>
                              <Plus size={13} aria-hidden />Add value</button>
                          )}
                        </fieldset>
                      )}
                      <div className="row wrap options">
                        {(type === "bar" || type === "pie" || type === "table") && x && (
                          <label className="inline"><input type="checkbox" checked={sortDesc}
                                 onChange={(e) => setSortDesc(e.target.checked)} /><span>Largest first</span></label>
                        )}
                        {(type === "bar" || type === "area") && (series || measures.length > 1) && (
                          <label className="inline"><input type="checkbox" checked={stacked}
                                 onChange={(e) => setStacked(e.target.checked)} /><span>Stacked</span></label>
                        )}
                        <label className="inline"><span>Show at most</span>
                          <input type="number" className="auto narrow-num" min={1} max={5000} value={limit}
                                 onChange={(e) => setLimit(Math.max(1, Math.min(5000, Number(e.target.value) || 1)))} />
                          <span>rows</span></label>
                      </div>
                    </>
                  )}
                </>
              )}
              {type !== "table" && (
                <label className="inline"><span>Numbers as</span>
                  <select className="auto" value={format} onChange={(e) => setFormat(e.target.value as "number" | "percent")}>
                    <option value="number">Numbers</option><option value="percent">Percent (0.25 → 25%)</option>
                  </select></label>
              )}
            </section>
          )}

          <section className="card form">
            <label className="inline"><span>Width on the dashboard</span>
              <select className="auto" value={width} onChange={(e) => setWidth(Number(e.target.value))}>
                {WIDTHS.map(([w, l]) => <option key={w} value={w}>{l}</option>)}
              </select></label>
          </section>
          <div className="row between">
            <span className="small muted">{problem}</span>
            <span className="row">
              <button type="button" onClick={() => go(`#/dashboards/${dashboardId}`)}>Cancel</button>
              <button className="primary" disabled={busy || !!problem}>
                {busy ? "Saving…" : tileId ? "Save tile" : "Add to dashboard"}</button>
            </span>
          </div>
        </div>

        <aside className="card tile-preview" aria-label="Preview">
          <div className="row between"><h3>{title || "Preview"}</h3><span className="muted small">Preview</span></div>
          <div className={`tile-body tile-${type}`}>
            {problem ? <p className="tile-empty">{problem}</p>
              : previewError ? <div className="tile-error" role="alert">{previewError}</div>
              : type === "text" ? <TileContent data={null} source={null} viz={viz} />
              : preview ? <TileContent data={preview} source={source} viz={viz} />
              : <div className="tile-skeleton" aria-busy="true" />}
          </div>
          {preview && <details className="small"><summary className="muted">SQL</summary><pre className="log">{preview.sql}</pre></details>}
        </aside>
      </form>
    </div>
  );
}
