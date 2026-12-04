import { type ReactNode, useEffect, useState } from "react";
import { api, ApiError, message, type Schedule, type SchedulePreview } from "../../api";
import { at } from "../../components";
import { Select } from "../../Select";

const EVERY = [5, 10, 15, 30, 60, 120, 180, 240, 360, 480, 720];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];

const everyLabel = (m: number) => m < 60 ? `${m} minutes` : m === 60 ? "hour" : `${m / 60} hours`;

/** Remembers the settings of every kind, so switching back and forth keeps what was typed. */
interface Draft { kind: Schedule["kind"]; minutes: number; times: string[]; days: number[];
  expression: string }

function draftOf(s: Schedule): Draft {
  return {
    kind: s.kind,
    minutes: s.kind === "every" ? s.minutes : 60,
    times: s.kind === "daily" ? s.times : ["06:00"],
    days: s.kind === "daily" ? s.days : ALL_DAYS,
    expression: s.kind === "cron" ? s.expression : "0 6 * * 1-5",
  };
}

function scheduleOf(d: Draft): Schedule {
  switch (d.kind) {
    case "every": return { kind: "every", minutes: d.minutes };
    case "daily": return { kind: "daily", times: d.times, days: d.days };
    case "cron": return { kind: "cron", expression: d.expression };
    default: return { kind: "manual" };
  }
}

export function ScheduleField({ value, onChange, error }: {
  value: Schedule; onChange: (s: Schedule) => void; error?: string;
}) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(value));
  const [preview, setPreview] = useState<SchedulePreview | null>(null);
  const [problem, setProblem] = useState("");

  function update(patch: Partial<Draft>) {
    const next = { ...draft, ...patch };
    setDraft(next);
    onChange(scheduleOf(next));
  }

  // Ask the server (it owns the timezone and the rules) once typing pauses.
  const key = JSON.stringify(scheduleOf(draft));
  useEffect(() => {
    if (draft.kind === "manual") { setPreview(null); setProblem(""); return; }
    const timer = window.setTimeout(() => {
      api.previewSchedule(scheduleOf(draft))
        .then((p) => { setPreview(p); setProblem(""); })
        .catch((e) => {
          setPreview(null);
          setProblem(e instanceof ApiError && e.fields.schedule ? e.fields.schedule : message(e));
        });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [key]);

  const KINDS: { kind: Draft["kind"]; label: string }[] = [
    { kind: "manual", label: "Manually" }, { kind: "every", label: "Repeatedly" },
    { kind: "daily", label: "At set times" }, { kind: "cron", label: "Cron" },
  ];
  const panel: Record<Draft["kind"], ReactNode> = {
    manual: <span className="muted small">Runs only when someone presses <strong>Run now</strong>.</span>,
    every: (
      <span className="row wrap">
        Every
        <Select className="auto" value={String(draft.minutes)} ariaLabel="Interval"
                onChange={(v) => update({ minutes: Number(v) })}
                options={EVERY.map((m) => ({ value: String(m), label: everyLabel(m) }))} />
        <span className="muted small">counted from midnight</span>
      </span>
    ),
    daily: (
      <span className="stack-sm">
        <span className="row wrap">
          {draft.times.map((t, i) => (
            <span key={i} className="time-chip">
              <input type="time" value={t} aria-label={`Time ${i + 1}`} required
                     onChange={(e) => update({ times: draft.times.map((x, j) =>
                       j === i ? e.target.value : x) })} />
              {draft.times.length > 1 && (
                <button type="button" className="link" aria-label={`Remove ${t}`}
                        onClick={() => update({ times: draft.times.filter((_, j) => j !== i) })}>
                  ✕</button>
              )}
            </span>
          ))}
          {draft.times.length < 24 && (
            <button type="button" className="small-btn"
                    onClick={() => update({ times: [...draft.times, "18:00"] })}>Add time</button>
          )}
        </span>
        <span className="row wrap day-row" role="group" aria-label="Days">
          {DAYS.map((d, i) => {
            const on = draft.days.includes(i);
            return (
              <button type="button" key={d} className={`day ${on ? "on" : ""}`} aria-pressed={on}
                      onClick={() => update({ days: on ? draft.days.filter((x) => x !== i)
                        : [...draft.days, i].sort() })}>{d}</button>
            );
          })}
        </span>
      </span>
    ),
    cron: (
      <span className="stack-sm">
        <input value={draft.expression} maxLength={120} aria-label="Cron expression"
               placeholder="0 6 * * 1-5" className="mono"
               onChange={(e) => update({ expression: e.target.value })} />
        <span className="muted small">minute hour day month weekday. Example:{" "}
          <code>0 6 * * 1-5</code> is 06:00 Monday to Friday.</span>
      </span>
    ),
  };

  return (
    <fieldset className="schedule">
      <legend>When to run</legend>
      <div className="segmented" role="group" aria-label="Schedule">
        {KINDS.map(({ kind, label }) => (
          <button type="button" key={kind} aria-pressed={draft.kind === kind}
                  onClick={() => update({ kind })}>{label}</button>
        ))}
      </div>
      <div className="sched-panel">
        {panel[draft.kind]}
        {preview && !problem && draft.kind !== "manual" && (
          <p className="muted small next-runs">
            Next runs ({preview.timezone}): {preview.next.slice(0, 3)
              .map((t) => at(t, preview.timezone)).join(" · ")}
          </p>
        )}
      </div>
      {(problem || error) && <span className="field-error" role="alert">{problem || error}</span>}
    </fieldset>
  );
}
