import {
  BellSimple, BookOpen, ChartBar, ClockCounterClockwise, Database, FlowArrow, Function, type Icon, List, Notebook,
  SidebarSimple, SignOut, SquaresFour, TerminalWindow, TrayArrowDown, UsersThree, X,
} from "@phosphor-icons/react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { api, SESSION_EXPIRED, type ConnectorKind, type Role, type User } from "./api";
import { Logo, Wordmark } from "./components";
import { go, useRoute } from "./router";
import { guide, useGuideTrail } from "./docs/GuideButton";
import { GuideSlot } from "./docs/GuideSlot";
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
import { Users } from "./pages/Users";

type NavItem = { id: string; label: string; icon: Icon; role: Role };
const ROLE_RANK: Record<Role, number> = { viewer: 0, editor: 1, admin: 2 };
const DocsPage = lazy(() => import("./pages/DocsPage"));

/** Grouped by the flow of work: bring data in, shape and explore it, then watch it. */
const NAV: { label: string | null; items: NavItem[] }[] = [
  { label: null, items: [
    { id: "overview", label: "Overview", icon: SquaresFour, role: "editor" },
    { id: "dashboards", label: "Dashboards", icon: ChartBar, role: "viewer" },
  ] },
  { label: "Ingest", items: [
    { id: "connections", label: "Connections", icon: FlowArrow, role: "editor" },
    { id: "sources", label: "Sources", icon: Database, role: "admin" },
    { id: "destinations", label: "Destinations", icon: TrayArrowDown, role: "admin" },
  ] },
  { label: "Analyze", items: [
    { id: "transformations", label: "Transformations", icon: Function, role: "editor" },
    { id: "sql", label: "SQL", icon: TerminalWindow, role: "editor" },
    { id: "notebooks", label: "Notebooks", icon: Notebook, role: "editor" },
  ] },
  { label: "Monitor", items: [
    { id: "runs", label: "Runs", icon: ClockCounterClockwise, role: "editor" },
  ] },
  { label: "Admin", items: [
    { id: "channels", label: "Notifications", icon: BellSimple, role: "admin" },
    { id: "users", label: "Users", icon: UsersThree, role: "admin" },
  ] },
  { label: "Help", items: [
    { id: "docs", label: "Docs", icon: BookOpen, role: "viewer" },
  ] },
];

const toId = (value?: string) => {
  const id = Number(value);
  return value && Number.isInteger(id) && id > 0 ? id : null;
};

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const route = useRoute();
  const [compact, setCompact] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const workspace = useRef<HTMLElement>(null);
  const guideTrail = useGuideTrail();
  // The Docs page has the whole guide; the panel stays closed behind it.
  useEffect(() => { if (route.startsWith("docs")) guide.close(); }, [route]);

  useEffect(() => setMenuOpen(false), [route]);

  useEffect(() => {
    // Any failure (401, or the server being unreachable) shows the sign-in form.
    const expired = () => setUser(null);
    window.addEventListener(SESSION_EXPIRED, expired);
    api.me().then(setUser).catch(expired);
    return () => window.removeEventListener(SESSION_EXPIRED, expired);
  }, []);

  const signOut = useCallback(async () => {
    await api.logout().catch(() => undefined);
    setUser(null);
    go("/");
  }, []);

  const [requested, sub, extra, more] = route.split("/");
  if (requested === "docs") {
    return (
      <Suspense fallback={<div className="loading" aria-busy="true">Loading documentation…</div>}>
        <DocsPage topic={sub} heading={extra} signedIn={!!user} />
      </Suspense>
    );
  }

  if (user === undefined) return <div className="loading" aria-busy="true">Loading…</div>;
  if (user === null) return <Login onSignedIn={setUser} />;
  if (user.mustChangePassword) {
    return <div className="auth password-gate">
      <Account user={user} onChanged={setUser} onSignOut={signOut} />
    </div>;
  }

  const canEdit = ROLE_RANK[user.role] >= ROLE_RANK.editor;
  const home = canEdit ? "overview" : "dashboards";
  const nav = NAV.map(({ label, items }) => ({
    label, items: items.filter((item) => ROLE_RANK[user.role] >= ROLE_RANK[item.role]),
  })).filter((group) => group.items.length);
  const top = requested || home;
  const exists = top === "account" || NAV.some((group) => group.items.some((i) => i.id === top));
  const allowed = (top === "account" || nav.some((group) => group.items.some((item) => item.id === top)))
    && (canEdit || top !== "dashboards" || extra !== "tiles");
  return (
    <div className={`shell${compact ? " compact-nav" : ""}${menuOpen ? " menu-open" : ""}${
      guideTrail.length ? " guide-open" : ""}`}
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
        <a href={`/${home}`} className="brand" onClick={() => setMenuOpen(false)}>
          <Logo /><Wordmark />
        </a>
        <div className="user-box">
          <a href="/account" className={`account-link${top === "account" ? " active" : ""}`}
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
          {nav.map((group) => (
            <div className="nav-group" key={group.label ?? "home"}>
              {group.label && <span className="nav-label">{group.label}</span>}
              {group.items.map(({ id, label, icon: ItemIcon }) => (
                <a key={id} href={`/${id}`} className={`nav-link${top === id ? " active" : ""}`}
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
      <main ref={workspace} className="main" tabIndex={-1}>
        {allowed ? page(top, sub, extra, more, user, setUser, signOut) : (
          <section className="page narrow">
            <h1>{exists ? "Page unavailable" : "Page not found"}</h1>
            <div className="card stack-sm">
              <p>{exists ? "Your role does not have access to this page."
                : `There is no page at /${route}. Check the address, or use the menu.`}</p>
              <p><a href={`/${home}`}>Back to {canEdit ? "Overview" : "Dashboards"}</a></p>
            </div>
          </section>
        )}
      </main>
      <GuideSlot />
    </div>
  );
}

function page(top: string, sub: string | undefined, extra: string | undefined,
              more: string | undefined, user: User, setUser: (u: User) => void,
              signOut: () => Promise<void>) {
  const isAdmin = user.role === "admin";
  switch (top) {
    case "account":
      return <Account user={user} onChanged={setUser} />;
    case "users":
      return <Users username={user.username} onSessionChanged={signOut} />;
    case "sources":
    case "destinations":
    case "channels":
      return connectorPage(top, sub, extra);
    case "connections": {
      const id = toId(sub);
      if (sub === "new") return <ConnectionEditor key="new" canManageConnectors={isAdmin} />;
      if (id && extra === "duplicate") {
        return <ConnectionEditor key={`duplicate-${id}`} duplicateId={id} canManageConnectors={isAdmin} />;
      }
      if (id && extra === "edit") {
        return <ConnectionEditor key={`edit-${id}`} id={id} canManageConnectors={isAdmin} />;
      }
      if (id) return <ConnectionDetail key={id} id={id} canManageConnectors={isAdmin} />;
      return <ConnectionList canManageConnectors={isAdmin} />;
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
      const canEdit = user.role !== "viewer";
      if (id && extra === "tiles") {
        const tile = toId(more);
        return <TileEditor key={`${id}-${more}`} dashboardId={id} tileId={tile ?? undefined} />;
      }
      return id ? <DashboardPage key={id} id={id} canEdit={canEdit} />
        : <DashboardList canEdit={canEdit} />;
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
      return <Overview canManageConnectors={isAdmin} />;
  }
}

function connectorPage(of: ConnectorKind, sub?: string, extra?: string) {
  if (sub === "new") return extra ? <ConnectorEditor key={`${of}-${extra}`} of={of} type={extra} />
    : <ConnectorPicker key={of} of={of} />;
  const id = toId(sub);
  if (id) return <ConnectorEditor key={`${of}-${id}`} of={of} id={id} />;
  return <ConnectorList key={of} of={of} />;
}
