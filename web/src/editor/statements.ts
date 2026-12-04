/** Splitting SQL text into statements, so the one under the cursor can be run alone. */

export interface Statement {
  /** Offsets in the text, without surrounding white space or the closing semicolon. */
  from: number;
  to: number;
  text: string;
}

/** Statements separated by semicolons outside strings, quoted names and comments.
 * A part that holds only comments or white space is not a statement. */
export function statements(sql: string): Statement[] {
  const found: Statement[] = [];
  let start = 0;
  let code = false;
  const close = (end: number) => {
    if (code) {
      let from = start;
      let to = end;
      while (from < to && /\s/.test(sql[from])) from++;
      while (to > from && /\s/.test(sql[to - 1])) to--;
      found.push({ from, to, text: sql.slice(from, to) });
    }
    start = end + 1;
    code = false;
  };
  let i = 0;
  while (i < sql.length) {
    const ch = sql[i];
    const next = sql[i + 1];
    if (ch === "-" && next === "-") {
      const end = sql.indexOf("\n", i);
      i = end < 0 ? sql.length : end;
    } else if (ch === "/" && next === "*") {
      const end = sql.indexOf("*/", i + 2);
      i = end < 0 ? sql.length : end + 2;
    } else if (ch === "'" || ch === '"') {
      code = true;
      i++;
      while (i < sql.length) {
        if (sql[i] === ch && sql[i + 1] === ch) i += 2; // '' or "" inside the quotes
        else if (sql[i] === ch) break;
        else i++;
      }
      i++;
    } else if (ch === ";") {
      close(i);
      i++;
    } else {
      if (!/\s/.test(ch)) code = true;
      i++;
    }
  }
  close(sql.length);
  return found;
}

/** The statement that holds the cursor; between two statements, the one before it. */
export function statementAt(list: Statement[], pos: number): Statement | null {
  let pick: Statement | null = null;
  for (const s of list) {
    if (s.from > pos) break;
    pick = s;
  }
  return pick ?? list[0] ?? null;
}

/** The offset of a 1-based line and column in the text. */
export function offsetOf(text: string, line: number, column: number): number {
  let offset = 0;
  for (let n = 1; n < line; n++) {
    const end = text.indexOf("\n", offset);
    if (end < 0) return text.length;
    offset = end + 1;
  }
  return Math.min(text.length, offset + Math.max(0, column - 1));
}
