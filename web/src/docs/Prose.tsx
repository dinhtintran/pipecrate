import { Info, Lightbulb, type Icon, WarningCircle, WarningOctagon } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ANCHOR, slug } from "./guide";
import "./prose.css";

/* A small Markdown syntax tree, enough for the two rewrites below. */
interface Node {
  type: string;
  value?: string;
  depth?: number;
  children?: Node[];
  data?: { hProperties?: Record<string, unknown> };
}

const CALLOUT = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*\n?/;
const CALLOUTS: Record<string, { label: string; icon: Icon }> = {
  note: { label: "Note", icon: Info },
  tip: { label: "Tip", icon: Lightbulb },
  important: { label: "Important", icon: WarningCircle },
  warning: { label: "Warning", icon: WarningOctagon },
  caution: { label: "Caution", icon: WarningOctagon },
};

function text(node: Node): string {
  return node.value ?? (node.children ?? []).map(text).join("");
}

/** Headings get ids ({#id} or from their text); `> [!IMPORTANT]` quotes become callouts. */
function guideSyntax() {
  return (tree: Node) => {
    const walk = (node: Node) => {
      if (node.type === "heading") {
        const last = node.children?.[node.children.length - 1];
        let id = "";
        if (last?.type === "text" && last.value) {
          const match = last.value.match(ANCHOR);
          if (match) {
            id = match[1];
            last.value = last.value.replace(ANCHOR, "");
          }
        }
        node.data = { hProperties: { id: id || slug(text(node)) } };
      }
      if (node.type === "blockquote") {
        const first = node.children?.[0];
        const lead = first?.type === "paragraph" ? first.children?.[0] : undefined;
        const match = lead?.type === "text" ? lead.value?.match(CALLOUT) : null;
        if (lead && match) {
          lead.value = lead.value!.slice(match[0].length);
          const kind = match[1].toLowerCase();
          node.data = { hProperties: { className: ["callout", `callout-${kind}`] } };
        }
      }
      node.children?.forEach(walk);
    };
    walk(tree);
  };
}

export function Prose({ markdown, link, className = "" }: {
  markdown: string;
  /** Turns a guide link (#anchor) into an href, or handles the click itself. */
  link: (anchor: string) => { href: string; onClick?: () => void };
  className?: string;
}) {
  return (
    <div className={`prose ${className}`}>
      <Markdown skipHtml remarkPlugins={[remarkGfm, guideSyntax]} components={{
        a: ({ href, children }) => {
          if (href?.startsWith("#")) {
            const target = link(href.slice(1));
            return <a href={target.href} onClick={target.onClick && ((event) => {
              event.preventDefault();
              target.onClick!();
            })}>{children}</a>;
          }
          return <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>;
        },
        h3: ({ id, children }) => <h2 id={id}>{children}</h2>,
        h4: ({ id, children }) => <h3 id={id}>{children}</h3>,
        table: ({ children }) => <div className="prose-table"><table>{children}</table></div>,
        blockquote: ({ className: kind, children }) => {
          const name = kind?.match(/callout-(\w+)/)?.[1];
          const callout = name ? CALLOUTS[name] : undefined;
          if (!callout) return <blockquote>{children}</blockquote>;
          const CalloutIcon = callout.icon;
          return (
            <aside className={kind} aria-label={callout.label}>
              <p className="callout-title">
                <CalloutIcon size={16} weight="fill" aria-hidden />{callout.label}
              </p>
              {children as ReactNode}
            </aside>
          );
        },
      }}>{markdown}</Markdown>
    </div>
  );
}
