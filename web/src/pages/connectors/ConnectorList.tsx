import { Plus } from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import {
  api, type Catalog, type Connector, connectorApi, type ConnectorKind, message,
} from "../../api";
import {
  absolute, type ChipStatus, go, StatusChip, TypeMark, when,
} from "../../components";
import { count, FilterSelect, matches, SearchBox, StatusFilter, Toolbar } from "../../listing";
import { KINDS } from "./kinds";
import { Pager, usePaged } from "../../pager";

export function ConnectorList({ of }: { of: ConnectorKind }) {
  const meta = KINDS[of];
  const conn = connectorApi(of);
  const [rows, setRows] = useState<Connector[] | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [testing, setTesting] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const channels = of === "channels";

  const load = useCallback(() => {
    Promise.all([conn.list(), conn.types()])
      .then(([d, c]) => { setRows(d); setCatalog(c); })
      .catch((e) => setError(message(e)));
  }, [of]);
  useEffect(load, [load]);

  async function retest(id: number) {
    setTesting(id);
    setError("");
    setNotice("");
    try {
      // Channels: posting a real test message is the useful check.
      const updated = channels ? await api.sendTest(id) : await conn.test(id);
      setRows((all) => all?.map((r) => (r.id === id ? updated : r)) ?? null);
      if (updated.delivery) {
        if (updated.delivery.ok) setNotice(`${updated.name}: ${updated.delivery.message}`);
        else setError(`${updated.name}: not delivered. ${updated.delivery.message}`);
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setTesting(null);
    }
  }

  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const statusOf = (d: Connector): ChipStatus => {
    const check = channels ? d.lastSent ?? (d.lastTest && !d.lastTest.ok ? d.lastTest : null)
      : d.lastTest;
    return !check ? "untested" : check.ok ? "working" : "failing";
  };
  const checkedAt = (d: Connector) => (channels ? d.lastSent?.at : d.lastTest?.at) ?? null;
  const base = (rows ?? []).filter((d) => matches(query, d.name, d.typeTitle, d.target)
    && (!type || d.type === type));
  const counts = count(base, statusOf);
  const visible = base.filter((d) => !status || statusOf(d) === status);
  const { items, pager } = usePaged(visible, of, `${query}|${type}|${status}`);
  const types = [...new Map((rows ?? []).map((d) => [d.type, d.typeTitle])).entries()]
    .map(([value, label]) => ({ value, label }));
  const platform = of === "destinations" ? catalog?.platform : null;
  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>{meta.title}</h1>
        <button className="primary" onClick={() => go(`/${of}/new`)}><Plus size={15} weight="bold" aria-hidden />Add {meta.singular}</button>
      </header>
      {error && <div className="banner error">{error}</div>}
      {notice && <div className="banner ok" role="status">{notice}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No {of} yet</strong></p>
          <p>{meta.emptyText}</p>
          <div className="row">
            {platform && (
              <button className="primary" onClick={() => go("/destinations/new/postgres")}>
                Use this platform's PostgreSQL
              </button>
            )}
            <button onClick={() => go(`/${of}/new`)}>Choose a {meta.singular}</button>
          </div>
        </section>
      ) : (
        <>
          <Toolbar active={!!(query || type || status)}
                   onClear={() => { setQuery(""); setType(""); setStatus(""); }}>
            <SearchBox value={query} onChange={setQuery} placeholder={`Search ${of} by name or address`} />
            <FilterSelect label="Type" value={type} onChange={setType} options={types} />
          </Toolbar>
          <StatusFilter order={["working", "failing", "untested"]} counts={counts} value={status}
                        onChange={setStatus} />
          <div className="list-table">
            <table className="table">
              <thead>
                <tr><th>Name</th><th className="hide-sm">{channels ? "Sends to" : "Address"}</th>
                  <th>Status</th><th className="hide-sm">{channels ? "Last message" : "Last checked"}</th><th /></tr>
              </thead>
              <tbody>
                {items.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <a className="name-cell" href={`/${of}/${d.id}`}>
                        <TypeMark type={d.type} />
                        <span><strong className="name">{d.name}</strong>
                          <span className="cell-sub">{d.typeTitle}</span></span>
                      </a>
                    </td>
                    <td className="hide-sm">{d.target}</td>
                    <td>
                      <StatusChip status={statusOf(d)} />
                      {statusOf(d) === "failing" && (
                        <span className="cell-sub error-text clamp"
                              title={(channels ? d.lastSent?.message : null) ?? d.lastTest?.message}>
                          {(channels ? d.lastSent?.message : null) ?? d.lastTest?.message}</span>
                      )}
                    </td>
                    <td className="hide-sm" title={absolute(checkedAt(d))}>
                      {checkedAt(d) ? when(checkedAt(d)) : <span className="muted">Never</span>}</td>
                    <td className="actions-cell">
                      <button className="small-btn" disabled={testing !== null}
                              onClick={() => retest(d.id)}>
                        {testing === d.id ? (channels ? "Sending…" : "Testing…")
                          : channels ? "Send test" : "Test"}
                      </button>
                      <button className="small-btn" onClick={() => go(`/${of}/${d.id}`)}>Edit</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {visible.length === 0 && <p className="list-empty">Nothing matches these filters.</p>}
            <Pager {...pager} noun={of === "channels" ? "channels" : of} />
          </div>
        </>
      )}
    </div>
  );
}

export function ConnectorPicker({ of }: { of: ConnectorKind }) {
  const meta = KINDS[of];
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    connectorApi(of).types().then(setCatalog).catch((e) => setError(message(e)));
  }, [of]);

  return (
    <div className="page">
      <header className="page-head">
        <a href={`/${of}`} className="back">← {meta.title}</a>
        <h1>Add a {meta.singular}</h1>
        <p className="muted">{meta.pickBlurb}</p>
      </header>
      {error && <div className="banner error">{error}</div>}
      <div className="type-grid">
        {catalog?.types.map((t) => (
          <button key={t.id} className="type-card" disabled={!t.available}
                  onClick={() => go(`/${of}/new/${t.id}`)}>
            <TypeMark type={t.id} />
            <span className="type-title">
              {t.title} {!t.available && <span className="soon">Soon</span>}
            </span>
            <span className="muted small">{t.description}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
