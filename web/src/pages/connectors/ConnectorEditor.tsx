import { type FormEvent, useEffect, useState } from "react";
import {
  api, ApiError, type Catalog, type Config, type Connector, connectorApi, type ConnectorKind,
  type FormField, message, type TelegramChats, type TestOutcome,
} from "../../api";
import { go, TestReport, TestStatus, TypeMark } from "../../components";
import { GuideButton } from "../../docs/GuideButton";
import { FilePicker } from "../../FilePicker";
import { KINDS } from "./kinds";
import { setAddress } from "../../router";

type Busy = "" | "testing" | "saving" | "deleting" | "sending" | "finding";
// Fields a platform destination still asks for; the platform supplies everything else.
const PLATFORM_FIELDS = new Set(["database", "schema"]);
const GUIDE_PREFIX: Record<ConnectorKind, string> = {
  sources: "source", destinations: "destination", channels: "channel",
};

function initialValues(fields: FormField[], config?: Config): Record<string, string> {
  const values: Record<string, string> = {};
  for (const f of fields) {
    if (f.secret) continue;
    const v = config?.[f.name] ?? f.default;
    values[f.name] = v === null || v === undefined ? "" : String(v);
  }
  return values;
}

export function ConnectorEditor({ of, type, id }: {
  of: ConnectorKind; type?: string; id?: number;
}) {
  const meta = KINDS[of];
  const conn = connectorApi(of);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [existing, setExisting] = useState<Connector | null>(null);
  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [secret, setSecret] = useState<Record<string, string>>({});
  const [files, setFiles] = useState<Record<string, File | undefined>>({});
  const [platform, setPlatform] = useState(false);
  const [busy, setBusy] = useState<Busy>("");
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState<TestOutcome | null>(null);
  const [notice, setNotice] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [delivery, setDelivery] = useState<{ ok: boolean; message: string } | null>(null);
  const [chats, setChats] = useState<TelegramChats | null>(null);

  useEffect(() => {
    Promise.all([conn.types(), id ? conn.get(id) : Promise.resolve(null)])
      .then(([c, d]) => {
        setCatalog(c);
        const kind = c.types.find((t) => t.id === (d?.type ?? type));
        if (!kind) return;
        setValues(initialValues(kind.fields, d?.config));
        if (d) {
          setExisting(d);
          setName(d.name);
          setPlatform(d.config.platform === true);
        } else if (of === "destinations" && c.platform && kind.id === "postgres") {
          setPlatform(true);
          setName("Platform warehouse");
          setValues((v) => ({ ...v, database: c.platform!.databases[0] }));
        }
      })
      .catch((e) => setError(message(e)));
  }, [of, type, id]);

  const kind = catalog?.types.find((t) => t.id === (existing?.type ?? type));
  if (catalog && !kind?.available) {
    return <div className="page"><div className="banner error">This {meta.singular} type is
      not available.</div></div>;
  }
  if (!catalog || !kind) {
    return <div className="page">{error ? <div className="banner error">{error}</div>
      : <p className="muted">Loading…</p>}</div>;
  }

  const offerPlatform = of === "destinations" && !!catalog.platform && kind.id === "postgres";
  const shown = (f: FormField) => {
    if (!f.depends) return true;
    const other = kind.fields.find((g) => g.name === f.depends);
    return (f.when ?? []).includes(values[f.depends] ?? String(other?.default ?? ""));
  };
  const visible = kind.fields.filter((f) => (!platform || PLATFORM_FIELDS.has(f.name)) && shown(f));

  function config(): Config {
    const out: Config = platform ? { platform: true } : {};
    for (const f of visible) {
      if (f.secret) continue;
      const raw = (values[f.name] ?? "").trim();
      out[f.name] = raw === "" ? null : f.kind === "number" ? Number(raw) : raw;
    }
    return out;
  }
  async function secretBody() {
    if (platform) return null;
    const out = { ...secret };
    for (const field of visible) {
      const file = field.kind === "file" ? files[field.name] : undefined;
      if (!file) continue;
      if (field.max_bytes && file.size > field.max_bytes) {
        const max = field.max_bytes.toLocaleString();
        throw new ApiError(422, "The file is too large.", { [field.name]: `Use up to ${max} bytes.` });
      }
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (field.encoding === "base64") {
        // Binary files (Excel) travel as base64; build it in chunks to stay within call limits.
        let binary = "";
        for (let i = 0; i < bytes.length; i += 0x8000) {
          binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        }
        out[field.name] = btoa(binary);
      } else {
        try {
          out[field.name] = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
        } catch {
          throw new ApiError(422, "Cannot read the file.", { [field.name]: "Choose a UTF-8 file." });
        }
      }
      out[`${field.name}Name`] = file.name;
    }
    return out;
  }

  async function run(kindOfWork: Busy, work: () => Promise<void>) {
    setBusy(kindOfWork);
    setError("");
    setNotice("");
    setDelivery(null);
    setFieldErrors({});
    try {
      await work();
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError) setFieldErrors(e.fields);
    } finally {
      setBusy("");
    }
  }

  const test = () => run("testing", async () => {
    setOutcome(await conn.testInput({ type: kind.id, config: config(),
                                     secret: await secretBody(), id: existing?.id }));
  });

  const save = (event: FormEvent) => {
    event.preventDefault();
    run("saving", async () => {
      const body = { name, type: kind.id, config: config(), secret: await secretBody() };
      const saved = existing ? await conn.update(existing.id, body) : await conn.create(body);
      setOutcome(saved.test ?? null);
      setSecret({});
      setFiles({});
      if (saved.test?.ok) {
        go(`/${of}`);
      } else {
        setExisting(saved);
        setNotice(`Saved, but the ${meta.testLabel.toLowerCase()} failed. Fix the settings or `
          + "try again later.");
        // Point the URL at the saved destination without remounting (keeps this report).
        if (!existing) setAddress(`/${of}/${saved.id}`);
      }
    });
  };

  const sendTest = () => run("sending", async () => {
    const result = await api.sendTest(existing!.id);
    setExisting(result);
    setDelivery(result.delivery ?? null);
  });

  const findChats = () => run("finding", async () => {
    const token = secret.botToken?.trim();
    setChats(await api.telegramChats(token ? { botToken: token } : { id: existing?.id }));
  });

  const remove = () => run("deleting", async () => {
    await conn.remove(existing!.id);
    go(`/${of}`);
  });

  const fieldError = (n: string) => fieldErrors[n] &&
    <span className="field-error" role="alert">{fieldErrors[n]}</span>;

  return (
    <div className="page">
      <header className="page-head">
        <a href={`/${of}`} className="back">← {meta.title}</a>
        <div className="row wrap">
          <TypeMark type={kind.id} />
          <h1>{existing ? existing.name : `Add ${kind.title}`}</h1>
          {existing && <TestStatus last={existing.lastTest} />}
          <span className="grow-right"><GuideButton anchor={`${GUIDE_PREFIX[of]}-${kind.id}`} /></span>
        </div>
        {existing && <p className="muted">{existing.target}</p>}
      </header>

      <div className="settings-layout">
        <form className="card form settings-form" onSubmit={save} noValidate>
          <h3>Configuration</h3>
          {error && <div className="banner error" role="alert">{error}</div>}
          {notice && <div className="banner warn" role="status">{notice}</div>}

          {offerPlatform && (
            <fieldset className="choice">
              <legend>Which PostgreSQL?</legend>
              <label className={`choice-opt ${platform ? "on" : ""}`}>
                <input type="radio" name="where" checked={platform}
                       onChange={() => setPlatform(true)} />
                <span><strong>This platform's PostgreSQL</strong>
                  <span className="muted small block">Already running here. No password needed.</span>
                </span>
              </label>
              <label className={`choice-opt ${!platform ? "on" : ""}`}>
                <input type="radio" name="where" checked={!platform}
                       onChange={() => setPlatform(false)} />
                <span><strong>Another server</strong>
                  <span className="muted small block">Any PostgreSQL you can reach from here.</span>
                </span>
              </label>
            </fieldset>
          )}

          <label>
            <span>Name</span>
            <input value={name} required maxLength={64} placeholder={kind.namePlaceholder ?? meta.namePlaceholder}
                   onChange={(e) => setName(e.target.value)} />
            {fieldError("name")}
          </label>

          <div className="fields">
            {visible.map((f) => {
              const value = f.secret ? secret[f.name] ?? "" : values[f.name] ?? "";
              const set = (v: string) => f.secret ? setSecret((s) => ({ ...s, [f.name]: v }))
                : setValues((s) => ({ ...s, [f.name]: v }));
              const platformDb = platform && f.name === "database";
              return (
                <label key={f.name} className={f.kind === "number" ? "narrow-field"
                  : f.kind === "textarea" ? "wide-field" : ""}>
                  <span>{f.label}{!f.required && f.default === null && !platformDb
                    && <span className="muted"> (optional)</span>}</span>
                  {platformDb ? (
                    <select value={value} onChange={(e) => set(e.target.value)}>
                      {catalog.platform!.databases.map((db) => <option key={db}>{db}</option>)}
                    </select>
                  ) : f.kind === "select" ? (
                    <select value={value} onChange={(e) => set(e.target.value)}>
                      {f.options.map((o) => <option key={o}>{o}</option>)}
                    </select>
                  ) : f.kind === "textarea" ? (
                    <textarea className="plain-textarea mono" rows={5} value={value}
                              placeholder={f.placeholder} spellCheck={false}
                              onChange={(e) => set(e.target.value)} />
                  ) : f.kind === "file" ? (
                    <FilePicker accept={f.accept} maxBytes={f.max_bytes} file={files[f.name]}
                                allowPaste={f.paste}
                                disabled={busy !== ""} hasSaved={!!existing?.hasSecret}
                                savedName={typeof existing?.config[`${f.name}Name`] === "string"
                                  ? String(existing.config[`${f.name}Name`]) : null}
                                onChange={(file) => setFiles((current) => ({ ...current,
                                                                            [f.name]: file }))} />
                  ) : (
                    <input value={value} placeholder={f.secret && existing?.hasSecret
                             ? "Saved; leave blank to keep" : f.placeholder}
                           type={f.kind === "password" ? "password" : f.kind === "number" ? "number" : "text"}
                           autoComplete={f.secret ? "new-password" : "off"}
                           onChange={(e) => set(e.target.value)} />
                  )}
                  {f.help && <span className="muted small">{f.help}</span>}
                  {f.doc && !platform && <span><GuideButton variant="link" anchor={f.doc}
                                                            label="How to get this" /></span>}
                  {fieldError(f.name)}
                </label>
              );
            })}
          </div>

          {kind.id === "telegram" && (
            <div className="helper">
              <div className="row between wrap">
                <span className="muted small">Message the bot in Telegram (or add it to a group and
                  post there), then find the chat here.</span>
                <button type="button" className="small-btn" disabled={busy !== ""}
                        onClick={findChats}>
                  {busy === "finding" ? "Looking…" : "Find chats"}
                </button>
              </div>
              {chats && (chats.chats.length === 0 ? (
                <p className="small muted">No messages to {chats.bot} yet. Send it any message,
                  then press Find chats again.</p>
              ) : (
                <ul className="chat-list">
                  {chats.chats.map((c) => (
                    <li key={c.id}>
                      <button type="button" className="small-btn"
                              onClick={() => setValues((v) => ({ ...v, chatId: c.id }))}>
                        Use
                      </button>
                      <span><strong>{c.title}</strong> <span className="muted small">
                        {c.type} · {c.id}</span></span>
                    </li>
                  ))}
                </ul>
              ))}
            </div>
          )}

          {outcome && <TestReport outcome={outcome} okTitle={meta.okTitle}
                                  failTitle={meta.failTitle} />}
          {delivery && (
            <div className={`banner ${delivery.ok ? "ok" : "error"}`} role="status">
              {delivery.ok ? delivery.message : `Not delivered: ${delivery.message}`}
            </div>
          )}

          <div className="row between wrap">
            <div className="row wrap">
              <button type="button" disabled={busy !== ""} onClick={test}>
                {busy === "testing" ? "Checking…" : meta.testLabel}
              </button>
              {of === "channels" && existing && (
                <button type="button" disabled={busy !== ""} onClick={sendTest}
                        title="Uses the saved settings">
                  {busy === "sending" ? "Sending…" : "Send test message"}
                </button>
              )}
            </div>
            <button className="primary" disabled={busy !== "" || !name.trim()}>
              {busy === "saving" ? "Saving and checking…" : existing ? "Save changes" : `Create ${meta.singular}`}
            </button>
          </div>
        </form>

        <aside className="card settings-guide" aria-label="Setup guide">
          <h3>{kind.title}</h3>
          <p className="muted small">{kind.description}</p>
          {visible.some((f) => f.secret) && (
            <p className="muted small">
              {existing?.hasSecret
                ? "Leave a credential field blank to keep its saved value."
                : "PipeCrate encrypts your credentials when you save."}
            </p>
          )}
          <p className="muted small">Use <strong>{meta.testLabel}</strong> to verify the settings before saving.</p>
          <p className="muted small"><strong>Setup guide</strong> opens the steps for {kind.title} next
            to this form, so you can follow them as you fill it in.</p>
        </aside>

        {existing && (
          <section className="card danger-zone">
            <div className="row between wrap">
              <div>
                <h3>Delete {meta.singular}</h3>
                <p className="muted small">{meta.deleteNote}</p>
              </div>
              {!confirmDelete ? (
                <button className="danger" onClick={() => setConfirmDelete(true)}>Delete…</button>
              ) : (
                <div className="row">
                  <button onClick={() => setConfirmDelete(false)}>Cancel</button>
                  <button className="danger solid" disabled={busy !== ""} onClick={remove}>
                    {busy === "deleting" ? "Deleting…" : "Delete permanently"}
                  </button>
                </div>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
