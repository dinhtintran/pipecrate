import {
  acceptCompletion, autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap,
} from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { python } from "@codemirror/lang-python";
import { sql } from "@codemirror/lang-sql";
import {
  bracketMatching, indentOnInput, indentUnit, syntaxHighlighting,
} from "@codemirror/language";
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search";
import { Compartment, EditorState, Prec, type Extension } from "@codemirror/state";
import {
  drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter, keymap,
  lineNumbers, placeholder as placeholderText, type ViewUpdate,
} from "@codemirror/view";
import { useEffect, useImperativeHandle, useRef } from "react";
import { api, message } from "../api";
import type { EditorHandle, EditorProps } from "./index";
import { highlight, namespace, Trino } from "./language";
import { statementHighlight } from "./statementHighlight";
import { statementAt, statements } from "./statements";

const theme = EditorView.theme({
  "&": { color: "var(--text)", backgroundColor: "var(--editor-bg)", fontSize: "13px" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.65" },
  ".cm-content": { padding: "10px 0", caretColor: "var(--accent)" },
  ".cm-line": { padding: "0 14px 0 10px" },
  ".cm-gutters": { backgroundColor: "var(--editor-gutter)", color: "var(--faint)",
                   border: "none", borderRight: "1px solid var(--border)" },
  ".cm-lineNumbers .cm-gutterElement": { padding: "0 10px 0 14px", minWidth: "36px",
                                        fontVariantNumeric: "tabular-nums", fontSize: "12px" },
  ".cm-activeLineGutter": { backgroundColor: "transparent", color: "var(--text-2)" },
  "&.cm-focused .cm-activeLine": { backgroundColor: "var(--editor-active-line)" },
  ".cm-activeLine": { backgroundColor: "transparent" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)", borderLeftWidth: "2px" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground":
    { backgroundColor: "var(--editor-selection)" },
  ".cm-selectionMatch": { backgroundColor: "var(--editor-match)" },
  "&.cm-focused .cm-matchingBracket": { backgroundColor: "var(--editor-match)",
                                        outline: "1px solid var(--accent-line)" },
  ".cm-placeholder": { color: "var(--faint)", fontStyle: "italic" },
  ".cm-tooltip": { border: "1px solid var(--border)", backgroundColor: "var(--surface)",
                   borderRadius: "var(--r-md)", boxShadow: "var(--shadow-pop)",
                   overflow: "hidden" },
  ".cm-tooltip.cm-tooltip-autocomplete > ul": { fontFamily: "var(--mono)", fontSize: "12.5px",
                                               maxHeight: "16em", minWidth: "240px" },
  ".cm-tooltip.cm-tooltip-autocomplete > ul > li": { padding: "3px 10px 3px 6px",
                                                    lineHeight: "1.5" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--accent-soft)",
                                                    color: "var(--text)" },
  ".cm-completionDetail": { color: "var(--faint)", fontStyle: "normal", marginLeft: "1.2em",
                            float: "right" },
  ".cm-completionMatchedText": { textDecoration: "none", color: "var(--accent)",
                                 fontWeight: "650" },
  ".cm-panels": { backgroundColor: "var(--surface-2)", color: "var(--text)",
                  borderColor: "var(--border)" },
  ".cm-panel.cm-search": { fontFamily: "var(--sans)", fontSize: "12.5px", padding: "6px 10px" },
  ".cm-panel.cm-search input, .cm-panel.cm-search button": { height: "28px", fontSize: "12.5px" },
  ".cm-searchMatch": { backgroundColor: "var(--editor-match)",
                       outline: "1px solid var(--accent-line)" },
  ".cm-searchMatch-selected": { backgroundColor: "var(--editor-selection)" },
});

/** Format SQL with sql-formatter's Trino dialect; Python is formatted by the server (Ruff). */
async function formatCode(language: "sql" | "python", code: string): Promise<string> {
  if (language === "python") return (await api.formatPython(code)).source;
  const { formatDialect, trino } = await import("sql-formatter");
  return formatDialect(code, { dialect: trino, keywordCase: "upper", tabWidth: 2,
                               linesBetweenQueries: 1 });
}

export default function CodeEditor(props: EditorProps) {
  const { value, language, ref } = props;
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const lang = useRef(new Compartment());
  const editable = useRef(new Compartment());

  async function format(): Promise<boolean> {
    const v = view.current;
    if (!v) return false;
    const { from, to } = v.state.selection.main;
    const whole = from === to;
    const code = whole ? v.state.doc.toString() : v.state.sliceDoc(from, to);
    if (!code.trim()) return true;
    try {
      const formatted = await formatCode(latest.current.language, code);
      if (formatted === code || view.current !== v) return true;
      const range = whole ? { from: 0, to: v.state.doc.length } : { from, to };
      v.dispatch({ changes: { ...range, insert: formatted },
                   selection: whole ? { anchor: Math.min(from, formatted.length) }
                     : { anchor: range.from, head: range.from + formatted.length },
                   userEvent: "input.format" });
      return true;
    } catch (e) {
      const text = e instanceof Error && !("status" in e) ? e.message.split("\n")[0] : message(e);
      latest.current.onFormatError?.(
        latest.current.language === "sql" ? `The SQL could not be formatted: ${text}` : text);
      return false;
    }
  }

  function languageExtension(): Extension {
    const p = latest.current;
    if (p.language === "python") return [python(), indentUnit.of("    ")];
    return [
      sql({ dialect: Trino, upperCaseKeywords: true, schema: namespace(p.schemaTree ?? null),
            defaultSchema: p.defaultSchema ?? undefined }),
      indentUnit.of("  "),
      p.statements ? statementHighlight((s) => latest.current.onRunStatement?.(s)) : [],
    ];
  }

  useEffect(() => {
    const keys = Prec.highest(keymap.of([
      { key: "Mod-Enter", run: () => { latest.current.onRun?.(); return !!latest.current.onRun; } },
      { key: "Shift-Enter", run: () => {
        if (!latest.current.onRunNext) return false;
        latest.current.onRunNext();
        return true;
      } },
      { key: "Shift-Alt-f", run: () => { void format(); return true; } },
      { key: "Tab", run: acceptCompletion },
    ]));
    const state = EditorState.create({
      doc: value,
      extensions: [
        keys,
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        history(),
        drawSelection(),
        indentOnInput(),
        bracketMatching(),
        closeBrackets(),
        autocompletion({ icons: false, activateOnTypingDelay: 120 }),
        highlightSelectionMatches(),
        syntaxHighlighting(highlight),
        keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap,
                   ...completionKeymap, indentWithTab]),
        theme,
        EditorView.contentAttributes.of({ "aria-label": props.ariaLabel ?? "Code" }),
        props.placeholder ? placeholderText(props.placeholder) : [],
        lang.current.of(languageExtension()),
        editable.current.of([EditorState.readOnly.of(!!props.readOnly),
                             EditorView.editable.of(!props.readOnly)]),
        EditorView.updateListener.of((update: ViewUpdate) => {
          if (update.docChanged) {
            const text = update.state.doc.toString();
            if (text !== latest.current.value) latest.current.onChange?.(text);
          }
          if (update.focusChanged && update.view.hasFocus) latest.current.onFocus?.();
          if (update.selectionSet || update.docChanged) {
            const head = update.state.selection.main.head;
            const line = update.state.doc.lineAt(head);
            latest.current.onCursor?.({ line: line.number, column: head - line.from + 1 });
          }
        }),
      ],
    });
    const v = new EditorView({ state, parent: host.current! });
    view.current = v;
    return () => { v.destroy(); view.current = null; };
    // Created once; later prop changes are applied by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The text changed outside the editor (loaded, previewed, undone in the page).
  useEffect(() => {
    const v = view.current;
    if (!v || v.state.doc.toString() === value) return;
    const head = Math.min(v.state.selection.main.head, value.length);
    v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value },
                 selection: { anchor: head } });
  }, [value]);

  useEffect(() => {
    view.current?.dispatch({ effects: lang.current.reconfigure(languageExtension()) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [language, props.schemaTree, props.defaultSchema, props.statements]);

  useEffect(() => {
    view.current?.dispatch({ effects: editable.current.reconfigure([
      EditorState.readOnly.of(!!props.readOnly), EditorView.editable.of(!props.readOnly)]) });
  }, [props.readOnly]);

  useImperativeHandle(ref, (): EditorHandle => ({
    focus: () => view.current?.focus(),
    insert(text) {
      const v = view.current;
      if (!v) return;
      v.dispatch(v.state.replaceSelection(text), { scrollIntoView: true });
      v.focus();
    },
    selection() {
      const v = view.current;
      if (!v) return "";
      const { from, to } = v.state.selection.main;
      return v.state.sliceDoc(from, to);
    },
    statement() {
      const v = view.current;
      if (!v) return null;
      return statementAt(statements(v.state.doc.toString()), v.state.selection.main.head);
    },
    select(from, to = from) {
      const v = view.current;
      if (!v) return;
      const max = v.state.doc.length;
      v.dispatch({ selection: { anchor: Math.min(from, max), head: Math.min(to, max) },
                   scrollIntoView: true });
      v.focus();
    },
    format,
  }), []);

  return <div ref={host} className={`code-editor ${props.className ?? ""}`}
              data-language={language} />;
}
