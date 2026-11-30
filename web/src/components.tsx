import { useEffect, useRef } from "react";
import type { Connector, RunInfo, RunStatus, TestOutcome } from "./api";

const MARKS: Record<string, { mark: string; tone: string }> = {
  postgres: { mark: "PG", tone: "blue" },
  lakehouse: { mark: "LH", tone: "teal" },
  bigquery: { mark: "BQ", tone: "teal" },
  clickhouse: { mark: "CH", tone: "amber" },
  sqlserver: { mark: "MS", tone: "rose" },
  s3: { mark: "S3", tone: "green" },
  mysql: { mark: "MY", tone: "amber" },
  mongodb: { mark: "MG", tone: "green" },
  ga4: { mark: "GA", tone: "amber" },
  "facebook-ads": { mark: "FB", tone: "blue" },
  haravan: { mark: "HV", tone: "teal" },
  kiotviet: { mark: "KV", tone: "green" },
  shopify: { mark: "SH", tone: "green" },
  "google-sheets": { mark: "GS", tone: "green" },
  hubspot: { mark: "HS", tone: "amber" },
  "rest-api": { mark: "{}", tone: "slate" },
  email: { mark: "@", tone: "slate" },
  slack: { mark: "SL", tone: "rose" },
  telegram: { mark: "TG", tone: "blue" },
};

export function TypeMark({ type }: { type: string }) {
  const m = MARKS[type] ?? { mark: type.slice(0, 2).toUpperCase(), tone: "slate" };
  return <span className={`mark tone-${m.tone}`} aria-hidden>{m.mark}</span>;
}

export function TestStatus({ last }: { last: Connector["lastTest"] }) {
  if (!last) return <span className="badge">Not tested</span>;
  return last.ok
    ? <span className="badge badge-ok">Working</span>
    : <span className="badge badge-error" title={last.message}>Failing</span>;
}

export function TestReport({ outcome, okTitle = "Connection works",
                             failTitle = "Connection test failed" }: {
  outcome: TestOutcome; okTitle?: string; failTitle?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // The report sits under the form; bring it into view when a new result arrives.
  useEffect(() => { ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); },
            [outcome]);
  return (
    <div ref={ref} className={`report ${outcome.ok ? "ok" : "error"}`} role="status">
      <strong>{outcome.ok ? okTitle : failTitle}</strong>
      <ul className="checks">
        {outcome.checks.map((c) => (
          <li key={c.id}>
            <span className={c.ok ? "ok-text" : "error-text"} aria-hidden>{c.ok ? "✓" : "✕"}</span>
            <div>
              <div>{c.label}</div>
              <div className="muted small">{c.detail}</div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function go(hash: string) {
  window.location.hash = hash;
}

const RUN_BADGE: Record<RunStatus, [string, string]> = {
  queued: ["badge", "Queued"],
  running: ["badge badge-info", "Running"],
  succeeded: ["badge badge-ok", "Succeeded"],
  failed: ["badge badge-error", "Failed"],
  cancelled: ["badge", "Cancelled"],
  skipped: ["badge", "Skipped"],
};

export function RunBadge({ status }: { status: RunStatus }) {
  const [cls, label] = RUN_BADGE[status] ?? ["badge", status];
  return <span className={cls}>{status === "running" && <span className="pulse" aria-hidden />}
    {label}</span>;
}

export function when(iso: string | null): string {
  if (!iso) return "—";
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return new Date(iso).toLocaleString();
}

export function duration(run: RunInfo): string {
  if (run.durationSeconds === null) return run.status === "running" ? "…" : "—";
  const s = run.durationSeconds;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export const isActive = (run?: RunInfo | null) =>
  run?.status === "queued" || run?.status === "running";

/** Run time in the app's timezone, e.g. "Thu 26 Nov, 06:00". */
export function at(iso: string, timeZone?: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    hour12: false, timeZone,
  });
}

export function rows(n: number | null): string {
  return n === null ? "—" : n.toLocaleString();
}

/** Poll `load` every `ms` while `active` is true (and the tab is visible). */
export function usePolling(load: () => void, active: boolean, ms: number) {
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, ms);
    return () => window.clearInterval(timer);
  }, [load, active, ms]);
}
