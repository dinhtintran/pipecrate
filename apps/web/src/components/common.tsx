import type { ReactNode } from "react";
import { ApiError } from "../api";
import type { Issue } from "../types";

export function Badge({ tone = "neutral", children }: {
  tone?: "neutral" | "ok" | "warn" | "error" | "info"; children: ReactNode;
}) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function maturityTone(maturity: string) {
  return maturity === "stable" ? "ok" : maturity === "experimental" ? "warn" : "error";
}

export function IssueList({ issues, empty }: { issues: Issue[]; empty?: string }) {
  if (issues.length === 0) return empty ? <p className="muted">{empty}</p> : null;
  return (
    <ul className="issues">
      {issues.map((issue, i) => (
        <li key={i} className={`issue issue-${issue.severity}`}>
          <div>
            <strong>{issue.severity}</strong>
            {issue.module && <code>{issue.module}</code>}
            <span>{issue.message}</span>
          </div>
          {issue.hint && <div className="hint">{issue.hint}</div>}
        </li>
      ))}
    </ul>
  );
}

export function ErrorBanner({ error, onClose }: { error: unknown; onClose?: () => void }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const issues = error instanceof ApiError ? error.issues : [];
  return (
    <div className="banner banner-error" role="alert">
      <div className="banner-head">
        <strong>{message}</strong>
        {onClose && <button className="link" onClick={onClose}>Dismiss</button>}
      </div>
      <IssueList issues={issues} />
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return <span className="spinner" aria-live="polite"><span className="dot" />{label}</span>;
}
