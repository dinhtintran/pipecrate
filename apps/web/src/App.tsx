import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Badge, ErrorBanner } from "./components/common";
import { Onboarding } from "./components/onboarding/Onboarding";
import { OpenProject } from "./components/OpenProject";
import { ProjectView } from "./components/ProjectView";
import { navigate, navigateOpen, readHash } from "./nav";
import type { ModuleInfo, ProjectSummary } from "./types";

export function App() {
  const [route, setRoute] = useState(readHash);
  const [modules, setModules] = useState<ModuleInfo[]>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [error, setError] = useState<unknown>(null);

  const refreshProjects = useCallback(
    () => api.projects().then(setProjects).catch(setError), []);

  useEffect(() => {
    const onHash = () => setRoute(readHash());
    window.addEventListener("hashchange", onHash);
    api.modules().then(setModules).catch(setError);
    refreshProjects();
    return () => window.removeEventListener("hashchange", onHash);
  }, [refreshProjects]);

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo" aria-hidden>▣</span>
          <div>
            <div className="brand-name">PipeCrate</div>
            <div className="brand-tag">Pick your stack. Ship your data platform.</div>
          </div>
        </div>
        <div className="row stretch">
          <button className="primary" onClick={() => navigate(null)}>New project</button>
          <button onClick={navigateOpen}>Open folder</button>
        </div>
        <nav className="project-list" aria-label="Projects">
          <div className="section-label">Projects</div>
          {projects.length === 0 && <p className="muted small">No projects yet.</p>}
          {projects.map((p) => (
            <a key={p.id} href={`#/p/${encodeURIComponent(p.id)}/modules`} title={p.path}
               className={`project-link ${route.project === p.id ? "active" : ""}`}>
              <span className="project-name">{p.id}</span>
              <span className="project-path">{shortPath(p.path)}</span>
              <span className="project-meta">
                {p.missing ? <Badge tone="error">folder missing</Badge>
                  : p.broken ? <Badge tone="error">invalid file</Badge>
                  : p.generated ? <Badge tone="ok">generated</Badge>
                  : <Badge>draft</Badge>}
                <span className="muted small">{p.modules.length} modules</span>
              </span>
            </a>
          ))}
        </nav>
      </aside>
      <main className="main">
        <ErrorBanner error={error} onClose={() => setError(null)} />
        {route.project ? (
          <ProjectView key={route.project} projectId={route.project} step={route.step}
                       modules={modules} onChanged={refreshProjects}
                       onForgotten={() => { refreshProjects(); window.location.hash = ""; }} />
        ) : route.step === "open" ? (
          <OpenProject onOpened={(id) => { refreshProjects(); navigate(id); }} />
        ) : route.step === "new" || projects.length === 0 ? (
          <Onboarding modules={modules} onCreated={refreshProjects}
                      onOpen={(id, step) => navigate(id, step)} />
        ) : (
          <div className="empty">
            <h1>Select a project</h1>
            <p className="muted">Choose a project on the left, or create a new one.</p>
          </div>
        )}
      </main>
    </div>
  );
}

function shortPath(path: string) {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 3 ? `…/${parts.slice(-3).join("/")}` : path;
}
