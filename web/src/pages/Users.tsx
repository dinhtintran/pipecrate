import { Copy, Plus } from "@phosphor-icons/react";
import { type FormEvent, useEffect, useState } from "react";
import { api, ApiError, type ManagedUser, message, ROLE_LABEL, type Role } from "../api";
import { absolute, when } from "../components";
import { matches, SearchBox, Toolbar } from "../listing";
import { Pager, usePaged } from "../pager";
import { Select } from "../Select";

const ROLE_OPTIONS: Role[] = ["viewer", "editor", "admin"];
const USERNAME = /^[a-z][a-z0-9._-]{1,31}$/;

function RoleSelect({ label, value, onChange, disabled }: {
  label: string; value: Role; onChange: (value: Role) => void; disabled: boolean;
}) {
  return (
    <Select className="auto" ariaLabel={label} value={value} disabled={disabled}
            onChange={(v) => onChange(v as Role)}
            options={ROLE_OPTIONS.map((role) => ({ value: role, label: ROLE_LABEL[role] }))} />
  );
}

type Action = { user: ManagedUser; kind: "role"; role: Role }
  | { user: ManagedUser; kind: "reset" | "delete" };

function TemporaryPassword({ username, password, onClose }: {
  username: string; password: string; onClose: () => void;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(password);
      setCopyStatus("Copied.");
    } catch {
      setCopyStatus("Select and copy the password below.");
    }
  }
  return (
    <section className="card stack-sm" aria-label="Temporary password">
      <h3>Temporary password for {username}</h3>
      <p className="muted small">
        Copy it now and share it with the user securely. They will choose a new password when they sign in.
      </p>
      <div className="row wrap">
        <code>{password}</code>
        <button onClick={copy}><Copy size={15} aria-hidden />Copy password</button>
        <button className="ghost" onClick={onClose}>Done</button>
      </div>
      {copyStatus && <small className="muted" role="status">{copyStatus}</small>}
    </section>
  );
}

export function Users({ username, onSessionChanged }: {
  username: string; onSessionChanged: () => Promise<void>;
}) {
  const [users, setUsers] = useState<ManagedUser[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<Role>("viewer");
  const [drafts, setDrafts] = useState<Partial<Record<number, Role>>>({});
  const [action, setAction] = useState<Action | null>(null);
  const [temporary, setTemporary] = useState<{ username: string; password: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [nameError, setNameError] = useState("");
  const [query, setQuery] = useState("");
  const shown = (users ?? []).filter((user) => matches(query, user.username, ROLE_LABEL[user.role]));
  const { items, pager } = usePaged(shown, "users", query);

  useEffect(() => { api.users().then(setUsers).catch((e) => setError(message(e))); }, []);

  function saveUser(user: ManagedUser) {
    setUsers((previous) => [...(previous ?? []).filter((row) => row.id !== user.id), user]
      .sort((a, b) => a.username.localeCompare(b.username)));
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const name = newName.trim().toLowerCase();
    setError("");
    setNameError("");
    if (!USERNAME.test(name)) {
      setNameError("Use 2–32 lowercase letters, digits, dots, dashes or underscores. Start with a letter.");
      return;
    }
    setBusy(true);
    try {
      const result = await api.addUser(name, newRole);
      saveUser(result.user);
      setTemporary({ username: result.user.username, password: result.temporaryPassword });
      setNewName("");
      setNewRole("viewer");
      setAdding(false);
    } catch (e) {
      if (e instanceof ApiError && e.fields.username) setNameError(e.fields.username);
      else setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!action || busy) return;
    setBusy(true);
    setError("");
    const { user, kind } = action;
    try {
      if (kind === "role") {
        saveUser(await api.changeRole(user.id, action.role));
        if (user.username === username) await onSessionChanged();
      } else if (kind === "reset") {
        const result = await api.resetUserPassword(user.id);
        saveUser(result.user);
        setTemporary({ username: user.username, password: result.temporaryPassword });
      } else {
        await api.deleteUser(user.id);
        setUsers((previous) => previous?.filter((row) => row.id !== user.id) ?? null);
        if (temporary?.username === user.username) setTemporary(null);
      }
      setAction(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page list">
      <header className="page-head row between">
        <h1>Users</h1>
        <button className="primary" disabled={adding || busy || users === null}
                onClick={() => setAdding(true)}><Plus size={15} aria-hidden />Add user</button>
      </header>
      {error && <div className="banner error" role="alert">{error}</div>}
      {adding && (
        <form className="card form" onSubmit={add}>
          <h3>New user</h3>
          <div className="fields">
            <label><span>Username</span>
              <input autoFocus required maxLength={32} value={newName} disabled={busy}
                     aria-invalid={!!nameError} onChange={(e) => setNewName(e.target.value)} />
              {nameError && <span className="field-error" role="alert">{nameError}</span>}
            </label>
            <label><span>Role</span>
              <RoleSelect label="New user role" value={newRole} onChange={setNewRole} disabled={busy} />
            </label>
          </div>
          <div className="row end">
            <button type="button" disabled={busy} onClick={() => { setAdding(false); setNameError(""); }}>Cancel</button>
            <button className="primary" disabled={busy || !newName.trim()}>Create user</button>
          </div>
        </form>
      )}
      {temporary && (
        <TemporaryPassword key={temporary.password} {...temporary} onClose={() => setTemporary(null)} />
      )}
      {action && (
        <div className="banner warn row between wrap" role="group" aria-label="Confirm user change">
          <span>{action.kind === "role"
            ? `Change ${action.user.username} to ${ROLE_LABEL[action.role]} and sign them out?`
            : action.kind === "reset"
              ? `Issue a temporary password for ${action.user.username} and sign them out?`
              : `Delete the account for ${action.user.username}?`}</span>
          <div className="row">
            <button disabled={busy} onClick={() => setAction(null)}>Cancel</button>
            <button className={action.kind === "delete" ? "danger solid" : "primary"}
                    disabled={busy} onClick={confirm}>
              {busy ? "Saving…" : action.kind === "delete" ? "Delete user" : "Confirm"}
            </button>
          </div>
        </div>
      )}
      {users === null ? (!error && <p className="muted">Loading…</p>) : (<>
        {users.length > 10 && (
          <Toolbar active={!!query} onClear={() => setQuery("")}>
            <SearchBox value={query} onChange={setQuery} placeholder="Search users by name or role" />
          </Toolbar>
        )}
        <div className="list-table">
          <table className="table">
            <thead><tr><th>User</th><th>Role</th><th>Password</th><th>Actions</th></tr></thead>
            <tbody>
              {items.map((user) => {
                const role = drafts[user.id] ?? user.role;
                const ownAccount = user.username === username;
                return (
                  <tr key={user.id}>
                    <td><strong>{user.username}</strong>{ownAccount && <span className="cell-sub">You</span>}</td>
                    <td>
                      <div className="row wrap">
                        <RoleSelect label={`Role for ${user.username}`} value={role} disabled={busy || !!action}
                                    onChange={(value) => setDrafts({ ...drafts, [user.id]: value })} />
                        {role !== user.role && (
                          <button disabled={busy || !!action} className="small-btn"
                                  onClick={() => setAction({ user, kind: "role", role })}>Save role</button>
                        )}
                      </div>
                    </td>
                    <td title={absolute(user.passwordChangedAt)}>
                      {user.mustChangePassword ? <span className="tag">Temporary</span> : when(user.passwordChangedAt)}
                    </td>
                    <td className="actions-cell">
                      {ownAccount ? <a href="/account">Account</a> : <>
                        <button className="small-btn" disabled={busy || !!action}
                                onClick={() => setAction({ user, kind: "reset" })}>Reset password</button>
                        <button className="small-btn danger" disabled={busy || !!action}
                                onClick={() => setAction({ user, kind: "delete" })}>Delete…</button>
                      </>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {shown.length === 0 && <p className="list-empty">No users match “{query}”.</p>}
          <Pager {...pager} noun="users" />
        </div>
      </>)}
    </div>
  );
}
