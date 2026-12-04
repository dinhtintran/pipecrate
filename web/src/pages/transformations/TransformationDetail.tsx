import { Pause, PencilSimple, Play } from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import { api, message, type RunInfo, type TransformationInfo } from "../../api";
import { at, go, isActive, usePolling } from "../../components";
import { RunHistory } from "../runs/RunPages";
import { MODE_LABEL } from "./TransformationList";
import { CodeEditor } from "../../editor";

export function TransformationDetail({ id }: { id: number }) {
  const [item, setItem] = useState<TransformationInfo | null>(null);
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<"" | "delete" | "cancel">("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([api.transformation(id), api.transformationRuns(id, 1)])
      .then(([t, r]) => { setItem(t); setRuns(r); })
      .catch((e) => setError(message(e)));
  }, [id]);
  useEffect(load, [load]);
  const active = isActive(runs?.[0]);
  usePolling(load, active, 2000);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await work();
      setConfirm("");
      load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  if (!item) {
    return <div className="page">{error ? <div className="banner error">{error}</div>
      : <p className="muted">Loading…</p>}</div>;
  }
  const manual = item.schedule.kind === "manual";
  return (
    <div className="page">
      <header className="page-head">
        <a href="/transformations" className="back">← Transformations</a>
        <div className="row between wrap">
          <div>
            <h1>{item.name}</h1>
            <p className="muted">
              Writes <code>{item.target}</code> · {MODE_LABEL[item.mode]}
              {item.mode === "merge" && <> · key <code>{item.keys.join(", ")}</code></>}
            </p>
          </div>
          <div className="row wrap">
            <button onClick={() => go(`/transformations/${id}/edit`)} disabled={active}>
              <PencilSimple size={15} aria-hidden />Edit</button>
            {active && (
              <button className="danger" disabled={busy} onClick={() => setConfirm("cancel")}>
                Cancel run…</button>
            )}
            <button className="primary" disabled={active || busy}
                    onClick={() => act(() => api.startTransformation(id))}>
              {active ? "Running…" : <><Play size={13} weight="fill" aria-hidden />Run now</>}
            </button>
          </div>
        </div>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}

      {confirm === "cancel" && runs?.[0] && (
        <div className="banner warn row between wrap">
          <span>Stop run #{runs[0].id}? The query is cancelled. A table that was being
            replaced keeps its previous content.</span>
          <span className="row">
            <button onClick={() => setConfirm("")}>Keep running</button>
            <button className="danger solid" disabled={busy}
                    onClick={() => act(() => api.cancelRun(runs[0].id))}>Cancel run</button>
          </span>
        </div>
      )}

      <section className="card row between wrap">
        <div>
          <h3>When it runs</h3>
          <p className="muted small">
            {manual && !item.afterConnection ? "Only when you press Run now."
              : <>
                {!manual && <>{item.scheduleText} ({item.timezone}).{" "}</>}
                {item.afterConnection && <>After each successful run of{" "}
                  <a href={`/connections/${item.afterConnection.id}`}>{item.afterConnection.name}</a>.{" "}</>}
                {item.paused ? <><strong>Paused</strong>: automatic runs are off until you
                  resume. Run now still works.</>
                  : !manual && item.nextRunAt && <>Next scheduled run {at(item.nextRunAt, item.timezone)}.</>}
              </>}
          </p>
        </div>
        <div className="row">
          {(!manual || item.afterConnection) && (item.paused ? (
            <button disabled={busy} onClick={() => act(() => api.resumeTransformation(id))}>
              <Play size={13} weight="fill" aria-hidden />Resume</button>
          ) : (
            <button disabled={busy} onClick={() => act(() => api.pauseTransformation(id))}>
              <Pause size={14} weight="fill" aria-hidden />Pause</button>
          ))}
          <button onClick={() => go(`/transformations/${id}/edit`)} disabled={active}>
            Change</button>
        </div>
      </section>

      <div className="grid">
        <section className="card flush">
          <div className="table-tools"><h3>Runs</h3></div>
          <RunHistory transformation={id} version={`${runs?.[0]?.id}:${runs?.[0]?.status}`}
                      empty={<p className="muted pad">No runs yet. Press <strong>Run now</strong> to
                        create the table.</p>} />
        </section>
        <section className="card">
          <h3>Query</h3>
          <div className="code-view"><CodeEditor language="sql" className="auto" value={item.sql}
                                                 readOnly ariaLabel="Query" /></div>
          <p className="muted small">
            Query the result in the <a href="/sql">SQL editor</a> or a{" "}
            <a href="/notebooks">notebook</a>: <code>SELECT * FROM {item.target}</code>
          </p>
        </section>
      </div>

      <section className="card danger-zone">
        <div className="row between">
          <div>
            <h3>Delete transformation</h3>
            <p className="muted small">Removes it and its run history. The table{" "}
              <code>{item.target}</code> stays in the lakehouse.</p>
          </div>
          {confirm !== "delete" ? (
            <button className="danger" disabled={active} onClick={() => setConfirm("delete")}>
              Delete…</button>
          ) : (
            <div className="row">
              <button onClick={() => setConfirm("")}>Cancel</button>
              <button className="danger solid" disabled={busy}
                      onClick={() => act(async () => {
                        await api.deleteTransformation(id);
                        go("/transformations");
                      })}>Delete permanently</button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
