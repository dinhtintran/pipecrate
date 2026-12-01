import { type FormEvent, useState } from "react";
import { api, message, type User } from "../api";
import { Logo, Wordmark } from "../components";

export function Login({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api.login(username, password));
    } catch (e) {
      setError(message(e));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <form className="card auth-card" onSubmit={submit}>
        <div className="brand">
          <Logo />
          <Wordmark />
        </div>
        <h1>Sign in</h1>
        {error && <div className="banner error" role="alert">{error}</div>}
        <label>
          <span>Username</span>
          <input value={username} autoComplete="username" required
                 onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>
          <span>Password</span>
          <input type="password" value={password} autoComplete="current-password" required
                 autoFocus onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button className="primary block" disabled={busy || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="muted small">
          First sign-in: the admin password is <code>PIPECRATE_ADMIN_PASSWORD</code> in the
          project's <code>.env</code> file. <a href="#/docs">Read the docs</a>.
        </p>
      </form>
    </div>
  );
}
