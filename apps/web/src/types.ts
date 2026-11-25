// Shapes returned by the local PipeCrate API (src/pipecrate/api/app.py).

export type Severity = "error" | "warning" | "info";

export interface Issue {
  severity: Severity;
  code: string;
  message: string;
  module: string | null;
  hint: string | null;
}

export type JsonSchema = {
  type?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  description?: string;
  minimum?: number;
  maximum?: number;
  enum?: unknown[];
};

export interface ModuleInfo {
  id: string;
  displayName: string;
  category: string;
  description: string;
  version: string;
  runtimeKind: string;
  maturity: "stable" | "experimental" | "unsupported";
  maturityNote: string;
  modes: string[];
  implicitProvider: boolean;
  provides: string[];
  dependencies: { capability: string; reason: string; when?: unknown }[];
  conflicts: string[];
  secrets: string[];
  memoryMb: number | null;
  defaults: Record<string, unknown>;
  schema: JsonSchema | null;
}

export interface ResolvedModule {
  id: string;
  displayName: string;
  category: string;
  explicit: boolean;
  mode: string;
  runtimeKind: string;
  reason: string;
}

export interface Edge {
  consumer: string;
  provider: string;
  capability: string;
  reason: string;
}

export interface Validation {
  ok: boolean;
  exitCode: number;
  issues: Issue[];
  order: string[];
  modules: ResolvedModule[];
  edges: Edge[];
  memoryMb: number;
}

export interface ModuleSelection {
  enabled?: boolean;
  mode?: string;
  config?: Record<string, unknown>;
}

export interface Spec {
  apiVersion: string;
  kind: string;
  metadata: { name: string; description?: string; industry?: string };
  spec: {
    deployment: { target: string; environment: string; bindAddress: string };
    modules: Record<string, ModuleSelection>;
    [key: string]: unknown;
  };
}

export interface ProjectSummary {
  id: string;
  path: string;
  missing: boolean;
  description: string;
  modules: string[];
  generated: boolean;
  broken: boolean;
}

export interface ProjectDetail {
  id: string;
  path: string;
  spec: Spec;
  generated: boolean;
  validation: Validation;
}

export interface FileChange {
  path: string;
  action: "create" | "update" | "unchanged" | "user-owned" | "conflict" | "delete" | "keep";
  ownership: "managed" | "seed";
  content?: string;
}

export interface Plan {
  moduleChanges: { module: string; change: string; explicit: boolean }[];
  fileChanges: FileChange[];
  summary: Record<string, number>;
  conflicts: string[];
}

export interface ServiceStatus {
  module: string;
  service: string;
  state: string;
  health: string;
  ports: string;
  exit_code: number | null;
}

export interface FolderListing {
  path: string;
  parent: string | null;
  roots: string[];
  isRoot: boolean;
  entries: { name: string; path: string; isProject: boolean }[];
  truncated: boolean;
}

export type FolderCheck =
  | { ok: true; path: string; exists: boolean; empty: boolean; project: string | null }
  | { ok: false; error: string };
