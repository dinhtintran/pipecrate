import {
  ArrowClockwise, ArrowLeft, ArrowRight, ChartBar, PencilSimple, Plus, Table, Trash,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import {
  api, type DashboardInfo, type DashboardSummary, message, type Tile, type TileData,
} from "../../api";
import { absolute, go, when } from "../../components";
import { matches, SearchBox, Toolbar } from "../../listing";
import { TileContent } from "./TileView";
import { Pager, usePaged } from "../../pager";

const UNTITLED = "Untitled dashboard";
const CHARTS = ["bar", "line", "area", "pie"];

export function DashboardList({ canEdit }: { canEdit: boolean }) {
  const [rows, setRows] = useState<DashboardSummary[] | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  useEffect(() => { api.dashboards().then(setRows).catch((e) => setError(message(e))); }, []);

  async function create() {
    setCreating(true);
    setError("");
    const taken = new Set((rows ?? []).map((r) => r.name.toLowerCase()));
    let name = UNTITLED;
    for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${UNTITLED} ${n}`;
    try {
      const made = await api.createDashboard({ name });
      go(`/dashboards/${made.id}`);
    } catch (e) {
      setError(message(e));
      setCreating(false);
    }
  }

  const createButton = canEdit && (
    <button className="primary" disabled={creating} onClick={create}>
      <Plus size={15} weight="bold" aria-hidden />{creating ? "Creating…" : "Create dashboard"}</button>
  );
  const visible = (rows ?? []).filter((d) => matches(query, d.name, d.description));
  const { items, pager } = usePaged(visible, "dashboards", query);
  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>Dashboards</h1>
        {createButton}
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <ChartBar size={28} aria-hidden />
          <p><strong>No dashboards yet</strong></p>
          {canEdit && <p>Put charts and numbers from your lakehouse tables on one page for everyone.</p>}
          {createButton}
        </section>
      ) : (
        <>
          <Toolbar active={!!query} onClear={() => setQuery("")}>
            <SearchBox value={query} onChange={setQuery} placeholder="Search dashboards" />
          </Toolbar>
          <div className="list-table">
            <table className="table">
              <thead><tr><th>Name</th><th className="hide-sm">Tiles</th><th>Changed</th></tr></thead>
              <tbody>
                {items.map((d) => (
                  <tr key={d.id} className="clickable" onClick={() => go(`/dashboards/${d.id}`)}>
                    <td>
                      <a className="name" href={`/dashboards/${d.id}`}>{d.name}</a>
                      {d.description && <span className="cell-sub clamp">{d.description}</span>}
                    </td>
                    <td className="hide-sm"><span className="tag">{d.tileCount} tile{d.tileCount === 1 ? "" : "s"}</span></td>
                    <td title={absolute(d.updatedAt)}>{when(d.updatedAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {visible.length === 0 && <p className="list-empty">No dashboards match “{query}”.</p>}
            <Pager {...pager} noun="dashboards" />
          </div>
        </>
      )}
    </div>
  );
}

type Loaded = { data?: TileData; error?: string; loading: boolean };

function TileCard({ tile, loaded, first, last, canEdit, onEdit, onMove, onDelete }: {
  tile: Tile; loaded?: Loaded; first: boolean; last: boolean; canEdit: boolean; onEdit: () => void;
  onMove: (step: -1 | 1) => void; onDelete: () => Promise<void>;
}) {
  const [asTable, setAsTable] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const chart = CHARTS.includes(tile.viz.type);
  return (
    <section className={`tile w-${tile.width} tile-${tile.viz.type}`} aria-label={tile.title || tile.viz.type}>
      <header className="tile-head">
        {(tile.title || tile.viz.type !== "text") && (
          <h3 className="tile-title" title={tile.title}>{tile.title || "Untitled tile"}</h3>
        )}
        <div className="tile-tools">
          {chart && (
            <button className="icon-btn" aria-pressed={asTable} title={asTable ? "Show chart" : "Show as table"}
                    aria-label={asTable ? "Show chart" : "Show as table"} onClick={() => setAsTable((v) => !v)}>
              {asTable ? <ChartBar size={16} aria-hidden /> : <Table size={16} aria-hidden />}</button>
          )}
          {canEdit && <>
            <button className="icon-btn" title="Edit tile" aria-label="Edit tile" onClick={onEdit}>
              <PencilSimple size={16} aria-hidden /></button>
            <button className="icon-btn" title="Move earlier" aria-label="Move earlier" disabled={first}
                    onClick={() => onMove(-1)}><ArrowLeft size={16} aria-hidden /></button>
            <button className="icon-btn" title="Move later" aria-label="Move later" disabled={last}
                    onClick={() => onMove(1)}><ArrowRight size={16} aria-hidden /></button>
            <button className="icon-btn" title="Delete tile" aria-label="Delete tile" onClick={() => setConfirm(true)}>
              <Trash size={16} aria-hidden /></button>
          </>}
        </div>
      </header>
      {confirm ? (
        <div className="tile-confirm">
          <span>Delete this tile? This cannot be undone.</span>
          <span className="row">
            <button onClick={() => setConfirm(false)}>Keep it</button>
            <button className="danger solid" onClick={onDelete}>Delete</button>
          </span>
        </div>
      ) : (
        <div className="tile-body">
          {loaded?.loading && !loaded.data ? <div className="tile-skeleton" aria-busy="true" />
            : loaded?.error ? <div className="tile-error" role="alert">{loaded.error}</div>
            : <TileContent data={loaded?.data ?? null} source={tile.source} viz={tile.viz} asTable={asTable} />}
        </div>
      )}
      {loaded?.data?.cachedAt && (
        <footer className="tile-foot" title={absolute(loaded.data.cachedAt)}>Updated {when(loaded.data.cachedAt)}</footer>
      )}
    </section>
  );
}

export function DashboardPage({ id, canEdit }: { id: number; canEdit: boolean }) {
  const [dash, setDash] = useState<DashboardInfo | null>(null);
  const [tiles, setTiles] = useState<Record<number, Loaded>>({});
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const fetchTile = useCallback((tile: Tile, refresh = false) => {
    if (!tile.source) return;
    setTiles((all) => ({ ...all, [tile.id]: { ...all[tile.id], loading: true, error: undefined } }));
    api.tileData(id, tile.id, refresh)
      .then((data) => setTiles((all) => ({ ...all, [tile.id]: { data, loading: false } })))
      .catch((e) => setTiles((all) => ({ ...all, [tile.id]: { error: message(e), loading: false } })));
  }, [id]);

  useEffect(() => {
    api.dashboard(id).then((d) => {
      setDash(d);
      d.tiles.forEach((t) => fetchTile(t));
    }).catch((e) => setError(message(e)));
  }, [id, fetchTile]);

  async function act(work: () => Promise<unknown>) {
    setError("");
    try {
      await work();
    } catch (e) {
      setError(message(e));
    }
  }

  function move(index: number, step: -1 | 1) {
    if (!dash) return;
    const order = [...dash.tiles];
    [order[index], order[index + step]] = [order[index + step], order[index]];
    setDash({ ...dash, tiles: order });
    act(async () => setDash(await api.orderTiles(id, order.map((t) => ({ id: t.id })))));
  }

  if (!dash) {
    return <div className="page">{error ? <div className="banner error">{error}</div>
      : <p className="muted">Loading…</p>}</div>;
  }
  return (
    <div className="page wide">
      <header className="page-head">
        <a href="/dashboards" className="back">← Dashboards</a>
        {canEdit && editing ? (
          <form className="stack-sm dash-rename" onSubmit={(e) => {
            e.preventDefault();
            act(async () => {
              const saved = await api.updateDashboard(id, { name, description });
              setDash({ ...dash, ...saved, tiles: dash.tiles });
              setEditing(false);
            });
          }}>
            <input value={name} maxLength={100} aria-label="Dashboard name" autoFocus required
                   onChange={(e) => setName(e.target.value)} />
            <input value={description} maxLength={2000} aria-label="Description"
                   placeholder="What this dashboard is for (optional)"
                   onChange={(e) => setDescription(e.target.value)} />
            <span className="row">
              <button className="primary" disabled={!name.trim()}>Save</button>
              <button type="button" onClick={() => setEditing(false)}>Cancel</button>
            </span>
          </form>
        ) : (
          <div className="row between wrap">
            <div>
              <h1>{dash.name}</h1>
              {dash.description && <p className="muted">{dash.description}</p>}
            </div>
            <div className="row wrap">
              {canEdit && (
                <button onClick={() => { setName(dash.name); setDescription(dash.description); setEditing(true); }}>
                  <PencilSimple size={15} aria-hidden />Rename</button>
              )}
              <button disabled={!dash.tiles.some((t) => t.source)}
                      onClick={() => dash.tiles.forEach((t) => fetchTile(t, true))}>
                <ArrowClockwise size={15} aria-hidden />Refresh</button>
              {canEdit && (
                <button className="primary" onClick={() => go(`/dashboards/${id}/tiles/new`)}>
                  <Plus size={15} weight="bold" aria-hidden />Add tile</button>
              )}
            </div>
          </div>
        )}
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}

      {dash.tiles.length === 0 ? (
        <section className="card empty-state">
          <ChartBar size={28} aria-hidden />
          <p><strong>This dashboard is empty</strong></p>
          {canEdit && <>
            <p>Add a chart, a number or a table from any lakehouse table.</p>
            <button className="primary" onClick={() => go(`/dashboards/${id}/tiles/new`)}>
              <Plus size={15} weight="bold" aria-hidden />Add tile</button>
          </>}
        </section>
      ) : (
        <div className="dash-grid">
          {dash.tiles.map((tile, i) => (
            <TileCard key={tile.id} tile={tile} loaded={tiles[tile.id]} first={i === 0} canEdit={canEdit}
                      last={i === dash.tiles.length - 1}
                      onEdit={() => go(`/dashboards/${id}/tiles/${tile.id}`)}
                      onMove={(step) => move(i, step)}
                      onDelete={() => act(async () => {
                        await api.deleteTile(id, tile.id);
                        setDash({ ...dash, tiles: dash.tiles.filter((t) => t.id !== tile.id) });
                      })} />
          ))}
        </div>
      )}

      {canEdit && <section className="card danger-zone row between">
        <div>
          <h3>Delete dashboard</h3>
          <p className="muted small">Removes the dashboard and its tiles. The tables they read stay.</p>
        </div>
        {confirmDelete ? (
          <div className="row">
            <button onClick={() => setConfirmDelete(false)}>Cancel</button>
            <button className="danger solid" onClick={() => act(async () => {
              await api.deleteDashboard(id);
              go("/dashboards");
            })}>Delete permanently</button>
          </div>
        ) : <button className="danger" onClick={() => setConfirmDelete(true)}>Delete…</button>}
      </section>}
    </div>
  );
}
