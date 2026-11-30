import { useCallback, useEffect, useState } from "react";
import { api, type ConnectorKind, type User } from "./api";
import { Account } from "./pages/Account";
import { ConnectionEditor } from "./pages/connections/ConnectionEditor";
import { ConnectionDetail, ConnectionList } from "./pages/connections/ConnectionPages";
import { ConnectorEditor } from "./pages/connectors/ConnectorEditor";
import { ConnectorList, ConnectorPicker } from "./pages/connectors/ConnectorList";
import { Login } from "./pages/Login";
import { NotebookList } from "./pages/notebooks/NotebookList";
import { NotebookPage } from "./pages/notebooks/NotebookPage";
import { Overview } from "./pages/Overview";
import { RunDetail, RunList } from "./pages/runs/RunPages";
import { SqlPage } from "./pages/sql/SqlPage";
import { TransformationDetail } from "./pages/transformations/TransformationDetail";
import { TransformationEditor } from "./pages/transformations/TransformationEditor";
import { TransformationList } from "./pages/transformations/TransformationList";

export const NAV = [
  { id: "overview", label: "Overview" },
  { id: "connections", label: "Connections" },
  { id: "transformations", label: "Transformations" },
  { id: "sources", label: "Sources" },
  { id: "destinations", label: "Destinations" },
  { id: "runs", label: "Runs" },
  { id: "sql", label: "SQL" },
  { id: "notebooks", label: "Notebooks" },
  { id: "channels", label: "Notifications" },
] as const;

function currentRoute(): string {
  return window.location.hash.replace(/^#\/?/, "") || "overview";
}

const toId = (value?: string) => {
  const id = Number(value);
  return value && Number.isInteger(id) && id > 0 ? id : null;
};

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [route, setRoute] = useState(currentRoute);

  useEffect(() => {
    const onHash = () => setRoute(currentRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    // Any failure (401, or the server being unreachable) shows the sign-in form.
    api.me().then(setUser).catch(() => setUser(null));
  }, []);

  const signOut = useCallback(async () => {
    await api.logout().catch(() => undefined);
    setUser(null);
    window.location.hash = "";
  }, []);

  if (user === undefined) return <div className="loading" aria-busy="true">Loading…</div>;
  if (user === null) return <Login onSignedIn={setUser} />;

  const [top, sub, extra] = route.split("/");
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo" aria-hidden>▣</span>
          <span className="brand-name">PipeCrate</span>
        </div>
        <nav className="nav" aria-label="Main">
          {NAV.map((item) => (
            <a key={item.id} href={`#/${item.id}`}
               className={`nav-link${top === item.id ? " active" : ""}`}
               aria-current={top === item.id ? "page" : undefined}>
              {item.label}
            </a>
          ))}
        </nav>
        <div className="grow" />
        <div className="user-box">
          <a href="#/account" className={`nav-link${top === "account" ? " active" : ""}`}>
            <span className="avatar" aria-hidden>{user.username.slice(0, 1).toUpperCase()}</span>
            {user.username}
          </a>
          <button className="link small" onClick={signOut}>Sign out</button>
        </div>
      </aside>
      <main className="main">{page(top, sub, extra, user, setUser)}</main>
    </div>
  );
}

function page(top: string, sub: string | undefined, extra: string | undefined, user: User,
              setUser: (u: User) => void) {
  switch (top) {
    case "account":
      return <Account user={user} onChanged={setUser} />;
    case "sources":
    case "destinations":
    case "channels":
      return connectorPage(top, sub, extra);
    case "connections": {
      const id = toId(sub);
      if (sub === "new") return <ConnectionEditor key="new" />;
      if (id && extra === "edit") return <ConnectionEditor key={`edit-${id}`} id={id} />;
      if (id) return <ConnectionDetail key={id} id={id} />;
      return <ConnectionList />;
    }
    case "transformations": {
      const id = toId(sub);
      if (sub === "new") return <TransformationEditor key="new" />;
      if (id && extra === "edit") return <TransformationEditor key={`edit-${id}`} id={id} />;
      if (id) return <TransformationDetail key={id} id={id} />;
      return <TransformationList />;
    }
    case "sql": {
      const id = toId(sub);
      return <SqlPage key={id ?? "new"} id={id ?? undefined} />;
    }
    case "notebooks": {
      const id = toId(sub);
      return id ? <NotebookPage key={id} id={id} /> : <NotebookList />;
    }
    case "runs": {
      const id = toId(sub);
      return id ? <RunDetail key={id} id={id} /> : <RunList />;
    }
    default:
      return <Overview user={user} />;
  }
}

function connectorPage(of: ConnectorKind, sub?: string, extra?: string) {
  if (sub === "new") return extra ? <ConnectorEditor key={`${of}-${extra}`} of={of} type={extra} />
    : <ConnectorPicker key={of} of={of} />;
  const id = toId(sub);
  if (id) return <ConnectorEditor key={`${of}-${id}`} of={of} id={id} />;
  return <ConnectorList key={of} of={of} />;
}
