import type { FolderCheck } from "../../types";
import { FolderPicker } from "../FolderPicker";
import { type Draft, ID_RE, targetFolder } from "./draft";

export function WorkspaceStep({ draft, check, update }: {
  draft: Draft; check: FolderCheck | null; update: (patch: Partial<Draft>) => void;
}) {
  const target = targetFolder(draft);
  return (
    <div className="form">
      <div className="grid-2">
        <label>
          <span>Project ID</span>
          <input value={draft.name} autoFocus placeholder="customer-data-platform"
                 onChange={(e) => update({ name: e.target.value.trim(), adopt: false })} />
          <small className={draft.name && !ID_RE.test(draft.name) ? "error-text" : "muted"}>
            Lowercase letters, digits and dashes; starts with a letter.
          </small>
        </label>
        <label>
          <span>Description <span className="muted">(optional)</span></span>
          <input value={draft.description} placeholder="What this platform is for"
                 onChange={(e) => update({ description: e.target.value })} />
        </label>
      </div>

      <fieldset>
        <legend>Working folder</legend>
        <FolderPicker value={draft.parent} onChange={(parent) => update({ parent, adopt: false })} />
        <div className="row">
          <label className="radio">
            <input type="radio" checked={!draft.useSelected}
                   onChange={() => update({ useSelected: false, adopt: false })} />
            Create a sub-folder named after the project
          </label>
          <label className="radio">
            <input type="radio" checked={draft.useSelected}
                   onChange={() => update({ useSelected: true, adopt: false })} />
            Use the selected folder itself
          </label>
        </div>
        <div className="target">
          <span className="muted small">Project folder</span>
          <code>{target || "Enter a project ID and choose a location"}</code>
          <FolderStatus check={check} />
          {check?.ok && check.exists && !check.empty && !check.project && (
            <label className="check small">
              <input type="checkbox" checked={draft.adopt}
                     onChange={(e) => update({ adopt: e.target.checked })} />
              Use this non-empty folder. Existing files are never overwritten; clashes are
              shown as conflicts.
            </label>
          )}
        </div>
      </fieldset>
    </div>
  );
}

function FolderStatus({ check }: { check: FolderCheck | null }) {
  if (!check) return null;
  if (!check.ok) return <span className="error-text small">{check.error}</span>;
  if (check.project) {
    return (
      <span className="warn-text small">
        This folder already holds project “{check.project}”. Use <a href="#/open">Open folder</a>.
      </span>
    );
  }
  if (!check.exists) return <span className="ok-text small">The folder will be created.</span>;
  if (check.empty) return <span className="ok-text small">Empty folder, ready to use.</span>;
  return <span className="warn-text small">This folder already contains files.</span>;
}
