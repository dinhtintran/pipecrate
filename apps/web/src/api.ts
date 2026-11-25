import type {
  FolderCheck, FolderListing, Issue, ModuleInfo, Plan, ProjectDetail, ProjectSummary, ServiceStatus, Spec, Validation,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string, public issues: Issue[] = []) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "X-PipeCrate-Client": "web" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = typeof data.error === "string" ? data.error
      : typeof data.detail === "string" ? data.detail
      : `Request failed (${response.status})`;
    throw new ApiError(response.status, message, data.issues ?? []);
  }
  return data as T;
}

const p = (id: string) => `/projects/${encodeURIComponent(id)}`;

export const api = {
  modules: () => request<ModuleInfo[]>("GET", "/modules"),
  projects: () => request<ProjectSummary[]>("GET", "/projects"),
  createProject: (body: { name: string; path: string; description: string; modules: string[];
                          adoptExisting: boolean }) =>
    request<ProjectDetail>("POST", "/projects", body),
  openProject: (path: string) => request<ProjectDetail>("POST", "/projects/open", { path }),
  forgetProject: (id: string) => request<{ removed: string }>("DELETE", p(id)),
  browse: (path?: string) => request<FolderListing>(
    "GET", `/folders/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`),
  checkFolder: (path: string) =>
    request<FolderCheck>("GET", `/folders/check?path=${encodeURIComponent(path)}`),
  project: (id: string) => request<ProjectDetail>("GET", p(id)),
  saveSpec: (id: string, spec: Spec) => request<ProjectDetail>("PUT", `${p(id)}/spec`, { spec }),
  plan: (id: string) =>
    request<{ validation: Validation; plan: Plan | null }>("POST", `${p(id)}/plan`),
  generate: (id: string, force: boolean) =>
    request<{ plan: Plan; applied: string[] }>("POST", `${p(id)}/generate`, { force }),
  up: (id: string, modules: string[] = []) =>
    request<{ status: ServiceStatus[]; envAdded: string[] }>("POST", `${p(id)}/runtime/up`,
      { modules }),
  down: (id: string, removeVolumes = false, confirm = "") =>
    request<{ stopped: boolean }>("POST", `${p(id)}/runtime/down`, { removeVolumes, confirm }),
  status: (id: string) => request<ServiceStatus[]>("GET", `${p(id)}/runtime/status`),
  logs: (id: string, module: string, tail = 300) =>
    request<{ logs: string }>(
      "GET", `${p(id)}/runtime/logs?module=${encodeURIComponent(module)}&tail=${tail}`),
};
