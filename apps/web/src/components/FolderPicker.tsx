import { useEffect, useState } from "react";
import { api } from "../api";
import type { FolderListing } from "../types";
import { Badge, ErrorBanner, Spinner } from "./common";

/** Server-side folder browser (browsers cannot expose absolute paths). Lists sub-folders
 *  inside the allowed locations; folders holding a pipecrate.yaml are marked. */
export function FolderPicker({ value, onChange, highlightProjects = false }: {
  value: string; onChange: (path: string) => void; highlightProjects?: boolean;
}) {
  const [listing, setListing] = useState<FolderListing | null>(null);
  const [typed, setTyped] = useState(value);
  const [error, setError] = useState<unknown>(null);

  async function go(path?: string) {
    setError(null);
    try {
      const next = await api.browse(path);
      setListing(next);
      setTyped(next.path);
      onChange(next.path);
    } catch (e) {
      setError(e);
    }
  }

  // Load once on mount; later navigation goes through go().
  useEffect(() => { go(value || undefined); }, []);

  const crumbs = listing ? breadcrumbs(listing) : [];

  return (
    <div className="picker">
      <div className="row">
        <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Folder path"
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); go(typed); } }} />
        <button type="button" onClick={() => go(typed)}>Go</button>
      </div>
      <ErrorBanner error={error} onClose={() => setError(null)} />
      {!listing ? <Spinner label="Loading folders…" /> : (
        <>
          <div className="crumbs small">
            {crumbs.map((c, i) => (
              <span key={c.path}>
                {i > 0 && <span className="muted"> / </span>}
                <button type="button" className="link" onClick={() => go(c.path)}>{c.name}</button>
              </span>
            ))}
          </div>
          <ul className="folder-list">
            {listing.parent && (
              <li><button type="button" className="folder" onClick={() => go(listing.parent!)}>
                <span aria-hidden>↩</span> ..</button></li>
            )}
            {listing.entries.length === 0 && <li className="muted small pad">No sub-folders.</li>}
            {listing.entries.map((e) => (
              <li key={e.path}>
                <button type="button" className={`folder ${e.isProject ? "is-project" : ""}`}
                        onClick={() => go(e.path)}>
                  <span aria-hidden>{e.isProject ? "▣" : "📁"}</span>
                  <span className="folder-name">{e.name}</span>
                  {e.isProject && <Badge tone={highlightProjects ? "ok" : "info"}>project</Badge>}
                </button>
              </li>
            ))}
          </ul>
          {listing.truncated && <p className="muted small">Showing the first 500 folders.</p>}
          {listing.roots.length > 1 && (
            <div className="row small">
              <span className="muted">Locations:</span>
              {listing.roots.map((r) => (
                <button type="button" key={r} className="link" onClick={() => go(r)}>{r}</button>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function breadcrumbs(listing: FolderListing) {
  const root = listing.roots.find((r) => listing.path === r || listing.path.startsWith(r + "/"))
    ?? listing.roots[0];
  const rest = listing.path.slice(root.length).split("/").filter(Boolean);
  const crumbs = [{ name: root, path: root }];
  let current = root;
  for (const part of rest) {
    current = `${current}/${part}`;
    crumbs.push({ name: part, path: current });
  }
  return crumbs;
}
