/** Syntax colours and the SQL dialect of the lakehouse (Trino), for CodeMirror. */
import { type Completion } from "@codemirror/autocomplete";
import { HighlightStyle } from "@codemirror/language";
import { PostgreSQL, type SQLNamespace, SQLDialect } from "@codemirror/lang-sql";
import { tags as t } from "@lezer/highlight";
import type { SqlSchemaTree } from "../api";

/** Trino is close to PostgreSQL's syntax; these are the words and functions it adds. */
export const Trino = SQLDialect.define({
  ...PostgreSQL.spec,
  doubleDollarQuotedStrings: false,
  keywords: `${PostgreSQL.spec.keywords} approx_distinct approx_percentile array_join
    at_timezone catalogs date_add date_diff date_format date_parse day_of_week
    day_of_year format_datetime from_iso8601_date from_iso8601_timestamp from_unixtime
    json_extract json_extract_scalar json_format json_parse lateral map_agg max_by min_by
    regexp_extract regexp_like regexp_replace sequence split to_unixtime try try_cast
    unnest week year_of_week`.replace(/\s+/g, " "),
  types: `${PostgreSQL.spec.types ?? ""} bigint boolean date decimal double integer
    ipaddress json map real row smallint timestamp tinyint uuid varbinary varchar`
    .replace(/\s+/g, " "),
});

/** Colours come from CSS variables (editor.css), so light and dark mode both follow. */
export const highlight = HighlightStyle.define([
  { tag: [t.keyword, t.operatorKeyword, t.modifier, t.controlKeyword, t.definitionKeyword,
          t.moduleKeyword], color: "var(--code-keyword)", fontWeight: "550" },
  { tag: [t.string, t.special(t.string), t.regexp], color: "var(--code-string)" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "var(--code-number)" },
  { tag: [t.comment, t.lineComment, t.blockComment], color: "var(--code-comment)",
    fontStyle: "italic" },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.standard(t.name)],
    color: "var(--code-function)" },
  { tag: [t.typeName, t.className, t.namespace], color: "var(--code-type)" },
  { tag: [t.definition(t.variableName), t.definition(t.propertyName)],
    color: "var(--code-definition)" },
  { tag: [t.propertyName, t.attributeName], color: "var(--code-property)" },
  { tag: [t.special(t.variableName), t.self], color: "var(--code-special)" },
  { tag: [t.operator, t.compareOperator, t.arithmeticOperator, t.logicOperator],
    color: "var(--code-operator)" },
  { tag: [t.punctuation, t.bracket, t.separator], color: "var(--code-punctuation)" },
  { tag: t.invalid, color: "var(--error)" },
]);

/** Schemas, tables and columns, in the shape lang-sql completes from. */
export function namespace(tree: SqlSchemaTree | null): SQLNamespace {
  const top: Record<string, SQLNamespace> = {};
  for (const schema of tree?.schemas ?? []) {
    const tables: Record<string, SQLNamespace> = {};
    for (const table of schema.tables) {
      tables[table.name] = {
        self: { label: table.name, type: "type", detail: `table in ${schema.name}` },
        children: table.columns.map((c): Completion => (
          { label: c.name, type: "property", detail: c.type })),
      };
    }
    top[schema.name] = {
      self: { label: schema.name, type: "namespace", detail: "schema" },
      children: tables,
    };
  }
  return top;
}
