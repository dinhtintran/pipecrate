/**
 * The user guide, read from docs/guide/*.md at build time. Files are joined in name order;
 * each `## ` heading starts a chapter, `### ` a section and `#### ` a subsection. A heading
 * may name its own anchor with `{#id}`; others get one from their text.
 */
const files = import.meta.glob("../../../docs/guide/*.md", {
  query: "?raw", import: "default", eager: true,
}) as Record<string, string>;

const source = Object.keys(files).sort().map((name) => files[name].trim()).join("\n\n");

export const ANCHOR = /\s*\{#([a-z0-9-]+)\}\s*$/;

export function slug(title: string): string {
  return title.toLowerCase().replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-");
}

/** "Google Sheets (preview) {#source-google-sheets}" -> title and anchor. */
export function heading(raw: string): { title: string; id: string } {
  const match = raw.match(ANCHOR);
  const title = raw.replace(ANCHOR, "").trim();
  return { title, id: match ? match[1] : slug(title) };
}

export interface Outline { title: string; id: string; level: 3 | 4 }
export interface Chapter { id: string; title: string; body: string; outline: Outline[] }
/** Where an anchor lives: its chapter, and the `###` section that holds it, if any. */
export interface Place { chapter: Chapter; section?: Outline; target: string }

function outline(body: string): Outline[] {
  const found: Outline[] = [];
  let fenced = false;
  for (const line of body.split("\n")) {
    if (/^\s*```/.test(line)) fenced = !fenced;
    const match = !fenced && line.match(/^(#{3,4}) (.+)$/);
    if (match) found.push({ ...heading(match[2]), level: match[1].length as 3 | 4 });
  }
  return found;
}

const [intro, ...parts] = source.split(/^## /m);
const introText = intro.replace(/^# .+$/m, "").trim();

export const chapters: Chapter[] = parts.map((part, index) => {
  const end = part.indexOf("\n");
  const { title, id } = heading(part.slice(0, end));
  const text = part.slice(end).trim();
  const body = index === 0 && introText ? `${introText}\n\n${text}` : text;
  return { id, title, body, outline: outline(body) };
});

const places = new Map<string, Place>();
for (const chapter of chapters) {
  places.set(chapter.id, { chapter, target: chapter.id });
  let section: Outline | undefined;
  for (const item of chapter.outline) {
    if (item.level === 3) section = item;
    if (!places.has(item.id)) places.set(item.id, { chapter, section, target: item.id });
  }
}

export function find(anchor: string): Place | undefined {
  return places.get(anchor);
}

/** The Markdown of one `###` section, without its own heading line. */
export function sectionBody(place: Place): string {
  if (!place.section) return place.chapter.body;
  const lines = place.chapter.body.split("\n");
  let fenced = false;
  let start = -1;
  let end = lines.length;
  for (let i = 0; i < lines.length; i += 1) {
    if (/^\s*```/.test(lines[i])) fenced = !fenced;
    if (fenced) continue;
    const match = lines[i].match(/^### (.+)$/);
    if (!match) continue;
    if (start >= 0) { end = i; break; }
    if (heading(match[1]).id === place.section.id) start = i + 1;
  }
  return lines.slice(start, end).join("\n").trim();
}

export const docsHref = (anchor: string) => {
  const place = find(anchor);
  if (!place) return "#/docs";
  return place.target === place.chapter.id ? `#/docs/${place.chapter.id}`
    : `#/docs/${place.chapter.id}/${place.target}`;
};
