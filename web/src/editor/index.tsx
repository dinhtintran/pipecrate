/** The code editor (CodeMirror), loaded on first use so it stays out of the main bundle. */
import { lazy, type Ref, Suspense } from "react";
import type { SqlSchemaTree } from "../api";
import type { Statement } from "./statements";

export interface EditorHandle {
  focus(): void;
  /** Replace the selection (or insert at the cursor). */
  insert(text: string): void;
  /** The selected text, or "". */
  selection(): string;
  /** The SQL statement under the cursor. */
  statement(): Statement | null;
  select(from: number, to?: number): void;
  /** Format the selection, or everything; false when it could not be formatted. */
  format(): Promise<boolean>;
}

export interface EditorProps {
  value: string;
  language: "sql" | "python";
  onChange?: (value: string) => void;
  /** Ctrl+Enter (⌘+Enter). */
  onRun?: () => void;
  /** Shift+Enter; when not given, Shift+Enter is a new line. */
  onRunNext?: () => void;
  /** The run marker of the statement under the cursor was pressed. */
  onRunStatement?: (statement: Statement) => void;
  onFocus?: () => void;
  onCursor?: (position: { line: number; column: number }) => void;
  onFormatError?: (message: string) => void;
  /** Tables and columns to complete. */
  schemaTree?: SqlSchemaTree | null;
  defaultSchema?: string | null;
  /** Tint the statement under the cursor when there are several. */
  statements?: boolean;
  placeholder?: string;
  ariaLabel?: string;
  readOnly?: boolean;
  className?: string;
  ref?: Ref<EditorHandle>;
}

const load = () => import("./CodeEditor");
const Lazy = lazy(load);

/** Start downloading the editor before it is shown. */
export function preloadEditor() { void load(); }

export function CodeEditor(props: EditorProps) {
  return (
    <Suspense fallback={<Fallback {...props} />}>
      <Lazy {...props} />
    </Suspense>
  );
}

/** The code as plain text while the editor loads, laid out like the editor. */
function Fallback({ value, className }: EditorProps) {
  return (
    <div className={`code-editor code-editor-loading ${className ?? ""}`} aria-busy="true">
      <pre>{value || " "}</pre>
    </div>
  );
}

const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
/** The modifier key for shortcuts on this computer. */
export const MOD = mac ? "⌘" : "Ctrl";
export const ALT = mac ? "⌥" : "Alt";
