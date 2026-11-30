import { type FormEvent, useState } from "react";
import { api, message, ROLE_LABEL, type User } from "../api";

const MIN_LENGTH = 12;

export function Account({ user, onChanged, onSignOut }: {
  user: User; onChanged: (u: User) => void; onSignOut?: () => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  const problem = next && next.length < MIN_LENGTH ? `Use at least ${MIN_LENGTH} characters.`
    : repeat && next !== repeat ? "The new passwords do not match." : "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDone(false);
    try {
      onChanged(await api.changePassword(current, next));
      setCurrent("");
      setNext("");
      setRepeat("");
      setDone(true);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page narrow">
      <header className="page-head">
        <h1>{user.mustChangePassword ? "Choose a new password" : "Account"}</h1>
        <p className="muted">
          Signed in as <strong>{user.username}</strong> ({ROLE_LABEL[user.role]}).
          {user.mustChangePassword ? " Replace your temporary password to continue."
            : ` Password last changed ${new Date(user.passwordChangedAt).toLocaleString()}.`}
        </p>
      </header>
      <form className="card form" onSubmit={submit}>
        {!user.mustChangePassword && <h3>Change password</h3>}
        {error && <div className="banner error" role="alert">{error}</div>}
        {done && <div className="banner ok" role="status">
          Password changed. Other devices were signed out.</div>}
        <label>
          <span>{user.mustChangePassword ? "Temporary password" : "Current password"}</span>
          <input type="password" autoComplete="current-password" value={current} required
                 autoFocus={user.mustChangePassword}
                 onChange={(e) => setCurrent(e.target.value)} />
        </label>
        <label>
          <span>New password</span>
          <input type="password" autoComplete="new-password" value={next} required
                 onChange={(e) => setNext(e.target.value)} />
        </label>
        <label>
          <span>Repeat new password</span>
          <input type="password" autoComplete="new-password" value={repeat} required
                 onChange={(e) => setRepeat(e.target.value)} />
        </label>
        {problem && <p className="small error-text">{problem}</p>}
        <div className="row end">
          {onSignOut && <button type="button" onClick={onSignOut}>Sign out</button>}
          <button className="primary" disabled={busy || !current || !next || !!problem
                                                 || next !== repeat}>
            {busy ? "Saving…" : "Change password"}
          </button>
        </div>
      </form>
    </div>
  );
}
