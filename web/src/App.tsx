import {
  BellSimple, ChartBar, ClockCounterClockwise, Database, FlowArrow, Function, type Icon, List, Notebook,
  SidebarSimple, SignOut, SquaresFour, TerminalWindow, TrayArrowDown, X,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type ConnectorKind, type User } from "./api";
import { Logo } from "./components";
import { Account } from "./pages/Account";
import { ConnectionEditor } from "./pages/connections/ConnectionEditor";
import { ConnectionDetail, ConnectionList } from "./pages/connections/ConnectionPages";
import { ConnectorEditor } from "./pages/connectors/ConnectorEditor";
import { ConnectorList, ConnectorPicker } from "./pages/connectors/ConnectorList";
import { DashboardList, DashboardPage } from "./pages/dashboards/DashboardPages";
import { TileEditor } from "./pages/dashboards/TileEditor";
import { Login } from "./pages/Login";
import { NotebookList } from "./pages/notebooks/NotebookList";
import { NotebookPage } from "./pages/notebooks/NotebookPage";
import { Overview } from "./pages/Overview";
import { RunDetail, RunList } from "./pages/runs/RunPages";
import { SqlPage } from "./pages/sql/SqlPage";
import { TransformationDetail } from "./pages/transformations/TransformationDetail";
import { TransformationEditor } from "./pages/transformations/TransformationEditor";
import { TransformationList } from "./pages/transformations/TransformationList";

type NavItem = { id: string; label: string; icon: Icon };

/** Grouped by the flow of work: bring data in, shape and explore it, then watch it. */
const NAV: { label: string | null; items: NavItem[] }[] = [
  { label: null, items: [
    { id: "overview", label: "Overview", icon: SquaresFour },
    { id: "dashboards", label: "Dashboards", icon: ChartBar },
  ] },
  { label: "Ingest", items: [
    { id: "connections", label: "Connections", icon: FlowArrow },
    { id: "sources", label: "Sources", icon: Database },
    { id: "destinations", label: "Destinations", icon: TrayArrowDown },
  ] },
  { label: "Analyze", items: [
    { id: "transformations", label: "Transformations", icon: Function },
    { id: "sql", label: "SQL", icon: TerminalWindow },
    { id: "notebooks", label: "Notebooks", icon: Notebook },
  ] },
  { label: "Monitor", items: [
    { id: "runs", label: "Runs", icon: ClockCounterClockwise },
    { id: "channels", label: "Notifications", icon: BellSimple },
  ] },
];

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
  const [compact, setCompact] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const workspace = useRef<HTMLElement>(null);

  useEffect(() => {
    const onHash = () => {
      setRoute(currentRoute());
      setMenuOpen(false);
    };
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

  const [top, sub, extra, more] = route.split("/");
  return (
    <div className={`shell${compact ? " compact-nav" : ""}${menuOpen ? " menu-open" : ""}`}
         onKeyDown={(event) => {
           if (event.key === "Escape" && menuOpen) {
             setMenuOpen(false);
             menuButton.current?.focus();
           }
         }}>
      <button className="skip-link" onClick={() => workspace.current?.focus()}>
        Skip to content
      </button>
      <header className="workspace-bar">
        <button className="icon-btn desktop-menu" type="button" aria-label="Compact navigation"
                title={compact ? "Expand navigation" : "Collapse navigation"}
                aria-controls="workspace-nav" aria-pressed={compact}
                onClick={() => setCompact((value) => !value)}>
          <SidebarSimple size={19} aria-hidden />
        </button>
        <button ref={menuButton} className="icon-btn mobile-menu" type="button" aria-label="Menu"
                aria-controls="workspace-nav" aria-expanded={menuOpen}
                onClick={() => setMenuOpen((value) => !value)}>
          {menuOpen ? <X size={19} aria-hidden /> : <List size={19} aria-hidden />}
        </button>
        <a href="#/overview" className="brand" onClick={() => setMenuOpen(false)}>
          <Logo /><span className="brand-name">PipeCrate</span>
        </a>
        <div className="user-box">
          <a href="#/account" className={`account-link${top === "account" ? " active" : ""}`}
             aria-label={`Account for ${user.username}`} title="Account"
             aria-current={top === "account" ? "page" : undefined}
             onClick={() => setMenuOpen(false)}>
            <span className="avatar" aria-hidden>{user.username.slice(0, 1).toUpperCase()}</span>
            <span>{user.username}</span>
          </a>
          <button className="icon-btn" onClick={signOut} title="Sign out" aria-label="Sign out">
            <SignOut size={17} aria-hidden />
          </button>
        </div>
      </header>
      <aside className="sidebar" id="workspace-nav">
        <nav className="nav" aria-label="Main">
          {NAV.map((group) => (
            <div className="nav-group" key={group.label ?? "home"}>
              {group.label && <span className="nav-label">{group.label}</span>}
              {group.items.map(({ id, label, icon: ItemIcon }) => (
                <a key={id} href={`#/${id}`} className={`nav-link${top === id ? " active" : ""}`}
                   aria-current={top === id ? "page" : undefined} aria-label={label} title={label}
                   onClick={() => {
                     if (menuOpen) workspace.current?.focus();
                     setMenuOpen(false);
                   }}>
                  <ItemIcon size={17} weight={top === id ? "fill" : "regular"} aria-hidden />
                  <span>{label}</span>
                </a>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      <main ref={workspace} className="main" tabIndex={-1}>{page(top, sub, extra, user, setUser, more)}</main>
    </div>
  );
}

function page(top: string, sub: string | undefined, extra: string | undefined, user: User,
              setUser: (u: User) => void,
              more?: string) {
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
    case "dashboards": {
      const id = toId(sub);
      if (id && extra === "tiles") {
        const tile = toId(more);
        return <TileEditor key={`${id}-${more}`} dashboardId={id} tileId={tile ?? undefined} />;
      }
      return id ? <DashboardPage key={id} id={id} /> : <DashboardList />;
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
      return <Overview />;
  }
}

function connectorPage(of: ConnectorKind, sub?: string, extra?: string) {
  if (sub === "new") return extra ? <ConnectorEditor key={`${of}-${extra}`} of={of} type={extra} />
    : <ConnectorPicker key={of} of={of} />;
  const id = toId(sub);
  if (id) return <ConnectorEditor key={`${of}-${id}`} of={of} id={id} />;
  return <ConnectorList key={of} of={of} />;
}
