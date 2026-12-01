import { ArrowLeft, MagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { Logo, Wordmark } from "../components";
import { chapters, docsHref, find } from "../docs/guide";
import { Prose } from "../docs/Prose";
import "./docs.css";

const docsPath = (topic: string, heading?: string) =>
  `#/docs/${topic}${heading ? "/" + heading : ""}`;

function searchDocs(query: string) {
  const terms = query.toLowerCase().trim().split(/\s+/);
  const matches = (text: string) => terms.every((term) => text.toLowerCase().includes(term));
  return chapters.flatMap((chapter) => [
    ...chapter.outline.filter((item) => matches(item.title)).map((item) => ({
      title: item.title, chapter: chapter.title, href: docsPath(chapter.id, item.id), match: true,
    })),
    ...(matches(chapter.title + " " + chapter.body) ? [{
      title: chapter.title, chapter: "", href: docsPath(chapter.id), match: matches(chapter.title),
    }] : []),
  ]).sort((a, b) => Number(b.match) - Number(a.match)).slice(0, 12);
}

export default function DocsPage({ topic, heading, signedIn }: {
  topic?: string;
  heading?: string;
  signedIn: boolean;
}) {
  // Old links named a section without its chapter (#/docs/<section>): find its chapter.
  const chapter = chapters.find((item) => item.id === topic)
    ?? (topic ? find(topic)?.chapter : undefined) ?? chapters[0];
  const target = heading ?? (topic && topic !== chapter.id ? topic : undefined);
  const [query, setQuery] = useState("");
  const results = query.trim() ? searchDocs(query) : null;

  useEffect(() => {
    const element = target ? document.getElementById(target) : null;
    if (element) element.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [chapter.id, target]);

  return (
    <div className="docs-site">
      <header className="docs-bar">
        <div className="docs-bar-inner">
          <a className="brand" href="#/docs" onClick={() => setQuery("")}><Logo /><Wordmark /></a>
          <span className="docs-bar-label">Docs</span>
          <a className="docs-return" href="#/">
            <ArrowLeft size={16} aria-hidden />
            {signedIn ? "Back to app" : "Sign in"}
          </a>
        </div>
      </header>
      <div className="docs-layout">
        <aside className="docs-sidebar">
          <div className="docs-search">
            <MagnifyingGlass size={16} aria-hidden />
            <input type="search" placeholder="Search docs" aria-label="Search documentation"
                   value={query} onChange={(event) => setQuery(event.target.value)} />
          </div>
          {results ? (
            <nav className="docs-topics" aria-label="Search results">
              {results.map((item) => (
                <a key={item.href} href={item.href} onClick={() => setQuery("")}>
                  {item.title}
                  {item.chapter && <small>{item.chapter}</small>}
                </a>
              ))}
              {results.length === 0 && <p className="muted" role="status">No matching topics.</p>}
            </nav>
          ) : (
            <>
              <nav className="docs-topics docs-topics-desktop" aria-label="Documentation topics">
                {chapters.map((item) => (
                  <a key={item.id} href={docsPath(item.id)}
                     aria-current={item.id === chapter.id ? "page" : undefined}>{item.title}</a>
                ))}
              </nav>
              <select className="docs-mobile-topics" aria-label="Documentation topic"
                      value={chapter.id} onChange={(event) => {
                        window.location.hash = docsPath(event.target.value);
                      }}>
                {chapters.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
              </select>
            </>
          )}
        </aside>
        <main className="docs-content">
          <article className="docs-article">
            <h1>{chapter.title}</h1>
            {chapter.outline.length > 0 && (
              <nav className="docs-outline" aria-label="On this page">
                {chapter.outline.filter((item) => item.level === 3).map((item) => (
                  <a key={item.id} href={docsPath(chapter.id, item.id)}>{item.title}</a>
                ))}
              </nav>
            )}
            <Prose markdown={chapter.body} link={(anchor) => ({ href: docsHref(anchor) })} />
          </article>
        </main>
      </div>
    </div>
  );
}
