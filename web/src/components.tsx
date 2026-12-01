import {
  BracketsCurly, CheckCircle, Circle, CircleNotch, Clock, Cloud, CloudArrowUp,
  FastForwardCircle, FileCsv, type Icon, MinusCircle, Plugs, Stack, XCircle,
} from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import type { Connector, RunInfo, RunStatus, TestOutcome } from "./api";

const CONNECTOR_LOGOS = new Map([
  ["postgres", "postgres.svg"],
  ["mysql", "mysql.svg"],
  ["lakehouse", "lakehouse.png"],
  ["bigquery", "bigquery.svg"],
  ["clickhouse", "clickhouse.svg"],
  ["sqlserver", "sqlserver.svg"],
  ["s3", "s3.svg"],
  ["mongodb", "mongodb.svg"],
  ["ga4", "ga4.svg"],
  ["facebook-ads", "facebook-ads.svg"],
  ["haravan", "haravan.png"],
  ["kiotviet", "kiotviet.png"],
  ["shopify", "shopify.svg"],
  ["google-sheets", "google-sheets.svg"],
  ["hubspot", "hubspot.svg"],
]);

const CHANNEL_MARKS = new Map([
  ["email", { mark: "@", tone: "slate" }],
  ["slack", { mark: "SL", tone: "rose" }],
  ["telegram", { mark: "TG", tone: "blue" }],
]);

// Destinations without a bundled logo yet use a plain icon.
const CONNECTOR_ICONS = new Map<string, Icon>([
  ["csv", FileCsv], ["rest-api", BracketsCurly], ["gcs", CloudArrowUp], ["adls", Cloud],
  ["fabric", Stack],
]);

export function TypeMark({ type }: { type: string }) {
  const logo = CONNECTOR_LOGOS.get(type);
  if (logo) {
    return (
      <span className="mark connector-logo" aria-hidden>
        <img src={`${import.meta.env.BASE_URL}connector-logos/${logo}`} alt="" />
      </span>
    );
  }
  const channel = CHANNEL_MARKS.get(type);
  if (channel) return <span className={`mark tone-${channel.tone}`} aria-hidden>{channel.mark}</span>;

  const Fallback = CONNECTOR_ICONS.get(type) ?? Plugs;
  return <span className="mark tone-slate" aria-hidden><Fallback size="65%" /></span>;
}

/** Outlined status chip with an icon: runs, connector tests and "never ran". */
export type ChipStatus = RunStatus | "initial" | "working" | "failing" | "untested";
type Tone = "ok" | "error" | "info" | "warn" | "neutral";
export const CHIP: Record<ChipStatus, { label: string; tone: Tone; icon: Icon }> = {
  initial: { label: "Not run yet", tone: "neutral", icon: Circle },
  queued: { label: "Queued", tone: "info", icon: Clock },
  running: { label: "Running", tone: "info", icon: CircleNotch },
  succeeded: { label: "Success", tone: "ok", icon: CheckCircle },
  failed: { label: "Failed", tone: "error", icon: XCircle },
  cancelled: { label: "Cancelled", tone: "neutral", icon: MinusCircle },
  skipped: { label: "Skipped", tone: "warn", icon: FastForwardCircle },
  working: { label: "Working", tone: "ok", icon: CheckCircle },
  failing: { label: "Failing", tone: "error", icon: XCircle },
  untested: { label: "Not tested", tone: "neutral", icon: Circle },
};

export function StatusChip({ status, title, count }: {
  status: ChipStatus; title?: string; count?: number;
}) {
  const { label, tone, icon: ChipIcon } = CHIP[status] ?? CHIP.initial;
  return (
    <span className={`chip chip-${tone}`} title={title}>
      <ChipIcon size={14} weight="bold" className={status === "running" ? "spin" : undefined}
                aria-hidden />
      {label}
      {count !== undefined && <span className="chip-count">{count}</span>}
    </span>
  );
}

export function TestStatus({ last }: { last: Connector["lastTest"] }) {
  return <StatusChip status={!last ? "untested" : last.ok ? "working" : "failing"}
                     title={last && !last.ok ? last.message : undefined} />;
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

export function RunBadge({ status }: { status: RunStatus }) {
  return <StatusChip status={status} />;
}

const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000], ["month", 2_592_000], ["day", 86_400], ["hour", 3_600], ["minute", 60],
];

/** "25 minutes ago", "in 3 minutes", "yesterday". The exact time is in absolute(). */
export function when(iso: string | null): string {
  if (!iso) return "—";
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  if (Math.abs(seconds) < 45) return seconds < 0 ? "just now" : "in a moment";
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size * 0.9 || unit === "minute") {
      return RELATIVE.format(Math.round(seconds / size), unit);
    }
  }
  return "—";
}

export function absolute(iso: string | null): string | undefined {
  return iso ? new Date(iso).toLocaleString() : undefined;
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

/** The PipeCrate mark (public/logo.svg: a crate with data pipes flowing in; it follows the
 * light or dark color scheme by itself) and the wordmark, "Crate" in deep sky blue. */
export function Logo() {
  return <img className="logo" src="/logo.svg" alt="" />;
}

export function Wordmark() {
  return <span className="brand-name">Pipe<span className="brand-accent">Crate</span></span>;
}
