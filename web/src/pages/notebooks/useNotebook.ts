import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Cell, message, type NotebookInfo } from "../../api";

export type SaveState = "saved" | "pending" | "saving" | "error";
interface Doc { name: string; cells: Cell[] }
const DELAY = 800;

/** Load a notebook and save every change shortly after it is made. */
export function useNotebook(id: number) {
  const [info, setInfo] = useState<NotebookInfo | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [loadError, setLoadError] = useState("");
  const [state, setState] = useState<SaveState>("saved");
  const [saveError, setSaveError] = useState<{ message: string; conflict: boolean } | null>(null);
  const docRef = useRef<Doc | null>(null);
  const base = useRef("");
  const edits = useRef(0);
  const savedEdits = useRef(0);
  const saving = useRef(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    api.notebook(id).then((nb) => {
      setInfo(nb);
      base.current = nb.updatedAt;
      docRef.current = { name: nb.name, cells: nb.cells };
      setDoc(docRef.current);
    }).catch((e) => setLoadError(message(e)));
  }, [id]);

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (saving.current) {
      timer.current = window.setTimeout(flush, DELAY);
      return;
    }
    const current = docRef.current;
    // A blank name is being retyped: wait for the next change.
    if (!current || edits.current === savedEdits.current || !current.name.trim()) return;
    const at = edits.current;
    saving.current = true;
    setState("saving");
    try {
      const saved = await api.saveNotebook(id, { ...current, baseUpdatedAt: base.current });
      base.current = saved.updatedAt;
      savedEdits.current = at;
      setSaveError(null);
      setState(edits.current === at ? "saved" : "pending");
      if (edits.current !== at) timer.current = window.setTimeout(flush, DELAY);
    } catch (e) {
      setState("error");
      setSaveError({ message: message(e),
                     conflict: e instanceof ApiError && e.detail.conflict === true });
    } finally {
      saving.current = false;
    }
  }, [id]);

  const change = useCallback((update: (doc: Doc) => Doc) => {
    if (!docRef.current) return;
    docRef.current = update(docRef.current);
    setDoc(docRef.current);
    edits.current += 1;
    setState((s) => (s === "error" ? s : "pending"));
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, DELAY);
  }, [flush]);

  // Unsaved changes: save when leaving the page, and warn before closing the tab.
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (edits.current !== savedEdits.current) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      if (edits.current !== savedEdits.current && !saving.current) flush();
    };
  }, [flush]);

  return { info, doc, docRef, loadError, state, saveError, change, flush };
}

export function newCellId(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
}
