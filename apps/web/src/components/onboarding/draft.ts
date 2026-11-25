import type { FolderCheck, ModuleInfo } from "../../types";
import { deepMerge, type Obj } from "../ConfigForm";
import { WAREHOUSES } from "./catalog";

export const ID_RE = /^[a-z][a-z0-9-]{0,62}$/;

export interface Draft {
  name: string;
  description: string;
  parent: string;
  useSelected: boolean;   // use the chosen folder itself instead of <parent>/<name>
  adopt: boolean;
  industry: string | null;
  warehouse: string | null;
  sources: string[];
  environment: "dev" | "staging" | "prod";
  config: Record<string, Obj>;  // full values (defaults merged) per module, edited in Configure
}

export const EMPTY_DRAFT: Draft = {
  name: "", description: "", parent: "", useSelected: false, adopt: false,
  industry: null, warehouse: null, sources: [], environment: "dev", config: {},
};

export function targetFolder(d: Draft): string {
  if (d.useSelected) return d.parent;
  return d.parent && d.name ? `${d.parent.replace(/\/$/, "")}/${d.name}` : "";
}

export function folderReady(d: Draft, check: FolderCheck | null): boolean {
  return check?.ok === true && !check.project && (check.empty || d.adopt);
}

/** Always part of a new project: the web app where users manage their pipelines. */
export const APP_MODULE = "pipecrate-runtime";

/** Modules the draft enables: the app, the warehouse's modules and selected source modules. */
export function draftModules(d: Draft, modules: ModuleInfo[]): ModuleInfo[] {
  const warehouse = WAREHOUSES.find((w) => w.id === d.warehouse);
  const ids = new Set([APP_MODULE, ...(warehouse?.modules ?? []), ...d.sources]);
  return modules.filter((m) => ids.has(m.id));
}

/** Config values for a module: what the user edited, else defaults plus the warehouse preset. */
export function moduleValue(d: Draft, m: ModuleInfo): Obj {
  if (d.config[m.id]) return d.config[m.id];
  const preset = WAREHOUSES.find((w) => w.id === d.warehouse)?.config?.[m.id] ?? {};
  return deepMerge(m.defaults, preset);
}
