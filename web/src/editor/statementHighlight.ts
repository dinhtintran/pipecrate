/** When the editor holds several SQL statements, the one under the cursor is tinted and gets
 * a run marker in the gutter: Ctrl+Enter runs that statement alone. */
import { type EditorState, type Extension, RangeSetBuilder, StateField } from "@codemirror/state";
import { Decoration, EditorView, gutter, GutterMarker } from "@codemirror/view";
import { type Statement, statementAt, statements } from "./statements";

function find(state: EditorState): Statement | null {
  const list = statements(state.doc.toString());
  return list.length < 2 ? null : statementAt(list, state.selection.main.head);
}

const same = (a: Statement | null, b: Statement | null) =>
  a === b || (!!a && !!b && a.from === b.from && a.to === b.to && a.text === b.text);

const current = StateField.define<Statement | null>({
  create: find,
  update(value, tr) {
    if (!tr.docChanged && !tr.selection) return value;
    const next = find(tr.state);
    return same(value, next) ? value : next;
  },
});

const lines = EditorView.decorations.compute([current], (state) => {
  const s = state.field(current);
  const builder = new RangeSetBuilder<Decoration>();
  if (!s) return builder.finish();
  const first = state.doc.lineAt(s.from).number;
  const last = state.doc.lineAt(s.to).number;
  for (let n = first; n <= last; n++) {
    const cls = `cm-statement${n === first ? " cm-statement-first" : ""}${
      n === last ? " cm-statement-last" : ""}`;
    builder.add(state.doc.line(n).from, state.doc.line(n).from, Decoration.line({ class: cls }));
  }
  return builder.finish();
});

class RunMarker extends GutterMarker {
  toDOM() {
    const el = document.createElement("span");
    el.className = "cm-run-marker";
    el.title = "Run this statement (Ctrl+Enter)";
    el.setAttribute("aria-hidden", "true");
    return el;
  }
}
const marker = new RunMarker();

export function statementHighlight(run: (s: Statement) => void): Extension {
  return [
    current,
    lines,
    gutter({
      class: "cm-run-gutter",
      lineMarker(view, line) {
        const s = view.state.field(current);
        return s && view.state.doc.lineAt(s.from).from === line.from ? marker : null;
      },
      lineMarkerChange: (update) =>
        update.startState.field(current) !== update.state.field(current),
      domEventHandlers: {
        mousedown(view, line) {
          const s = view.state.field(current);
          if (!s || view.state.doc.lineAt(s.from).from !== line.from) return false;
          run(s);
          return true;
        },
      },
    }),
  ];
}
