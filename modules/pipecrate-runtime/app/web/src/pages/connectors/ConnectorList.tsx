import { useCallback, useEffect, useState } from "react";
import { type Catalog, type Connector, connectorApi, type ConnectorKind, message } from "../../api";
import { go, TestStatus, TypeMark } from "../../components";
import { KINDS } from "./kinds";

export function ConnectorList({ of }: { of: ConnectorKind }) {
  const meta = KINDS[of];
  const conn = connectorApi(of);
  const [rows, setRows] = useState<Connector[] | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [testing, setTesting] = useState<number | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    Promise.all([conn.list(), conn.types()])
      .then(([d, c]) => { setRows(d); setCatalog(c); })
      .catch((e) => setError(message(e)));
  }, [of]);
  useEffect(load, [load]);

  async function retest(id: number) {
    setTesting(id);
    setError("");
    try {
      const updated = await conn.test(id);
      setRows((all) => all?.map((r) => (r.id === id ? updated : r)) ?? null);
    } catch (e) {
      setError(message(e));
    } finally {
      setTesting(null);
    }
  }

  const platform = of === "destinations" ? catalog?.platform : null;
  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1>{meta.title}</h1>
          <p className="muted">{meta.blurb}</p>
        </div>
        <button className="primary" onClick={() => go(`#/${of}/new`)}>Add {meta.singular}</button>
      </header>
      {error && <div className="banner error">{error}</div>}
      {rows === null ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <section className="card empty-state">
          <p><strong>No {of} yet</strong></p>
          <p>{meta.emptyText}</p>
          <div className="row">
            {platform && (
              <button className="primary" onClick={() => go("#/destinations/new/postgres")}>
                Use this platform's PostgreSQL
              </button>
            )}
            <button onClick={() => go(`#/${of}/new`)}>Choose a {meta.singular}</button>
          </div>
        </section>
      ) : (
        <section className="card flush">
          <table className="table">
            <thead>
              <tr><th>Name</th><th className="hide-sm">Where</th><th>Status</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id}>
                  <td>
                    <a className="name-cell" href={`#/${of}/${d.id}`}>
                      <TypeMark type={d.type} />
                      <span>
                        <strong>{d.name}</strong>
                        <span className="muted small block">{d.typeTitle}</span>
                      </span>
                    </a>
                  </td>
                  <td className="small hide-sm">{d.target}</td>
                  <td>
                    <TestStatus last={d.lastTest} />
                    {d.lastTest && !d.lastTest.ok && (
                      <div className="small error-text clamp">{d.lastTest.message}</div>
                    )}
                  </td>
                  <td className="actions-cell">
                    <button className="small-btn" disabled={testing !== null}
                            onClick={() => retest(d.id)}>
                      {testing === d.id ? "Testing…" : "Test"}
                    </button>
                    <button className="small-btn" onClick={() => go(`#/${of}/${d.id}`)}>
                      Edit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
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
        <a href={`#/${of}`} className="back">← {meta.title}</a>
        <h1>Add a {meta.singular}</h1>
        <p className="muted">{meta.pickBlurb}</p>
      </header>
      {error && <div className="banner error">{error}</div>}
      <div className="type-grid">
        {catalog?.types.map((t) => (
          <button key={t.id} className="type-card" disabled={!t.available}
                  onClick={() => go(`#/${of}/new/${t.id}`)}>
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
