import { useEffect, useState } from "react";
import { api } from "../api";
import type { FolderCheck } from "../types";
import { ErrorBanner } from "./common";
import { FolderPicker } from "./FolderPicker";

/** Add an existing project folder (one with a pipecrate.yaml) to the managed list. */
export function OpenProject({ onOpened }: { onOpened: (id: string) => void }) {
  const [path, setPath] = useState("");
  const [check, setCheck] = useState<FolderCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!path) return;
    api.checkFolder(path).then(setCheck).catch(setError);
  }, [path]);

  async function open() {
    setBusy(true);
    setError(null);
    try {
      onOpened((await api.openProject(path)).id);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const isProject = check?.ok === true && check.project !== null;

  return (
    <div className="page narrow">
      <header className="page-head">
        <h1>Open folder</h1>
        <p className="muted">
          Browse to a folder that contains a <code>pipecrate.yaml</code> (folders marked “project”).
          PipeCrate adds it to your list and manages it from then on.
        </p>
      </header>
      <ErrorBanner error={error} onClose={() => setError(null)} />
      <div className="card form">
        <FolderPicker value={path} onChange={setPath} highlightProjects />
        <div className="actions">
          <button className="primary" disabled={!isProject || busy} onClick={open}>
            {busy ? "Opening…" : isProject && check?.ok ? `Open “${check.project}”` : "Open project"}
          </button>
          {check?.ok && !check.project && (
            <span className="muted small">This folder has no pipecrate.yaml. Open a project
              folder or <a href="#/new">create a new project</a>.</span>
          )}
          {check && !check.ok && <span className="error-text small">{check.error}</span>}
        </div>
      </div>
    </div>
  );
}
