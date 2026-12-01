import { ArrowLeft, ArrowSquareOut, BookOpenText, X } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import { docsHref, find, sectionBody } from "./guide";
import { guide } from "./GuideButton";
import { Prose } from "./Prose";

/** The guide beside the page: one section, so people can read and fill in a form at once. */
export default function GuidePanel({ trail }: { trail: string[] }) {
  const anchor = trail[trail.length - 1];
  const place = find(anchor);
  const panel = useRef<HTMLElement>(null);
  const body = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const scroller = body.current;
    if (!scroller) return;
    const target = place && place.target !== (place.section?.id ?? place.chapter.id)
      ? scroller.querySelector<HTMLElement>(`[id="${CSS.escape(place.target)}"]`) : null;
    if (target) {
      scroller.scrollTop = target.offsetTop - 12;
      target.classList.remove("doc-target");
      void target.offsetWidth; // restart the highlight when the same heading is chosen again
      target.classList.add("doc-target");
    } else {
      scroller.scrollTop = 0;
    }
  }, [anchor, trail.length, place]);

  useEffect(() => {
    // preventScroll: focusing the panel must not move the page the person is filling in.
    if (trail.length === 1) panel.current?.focus({ preventScroll: true });
  }, [anchor, trail.length]);

  const title = place ? (place.section?.title ?? place.chapter.title) : "Guide";
  return (
    <aside id="guide-panel" ref={panel} className="guide-panel" tabIndex={-1}
           aria-label={`Guide: ${title}`}
           onKeyDown={(event) => { if (event.key === "Escape") guide.close(); }}>
      <header className="guide-head">
        <div className="guide-head-row">
          {trail.length > 1 ? (
            <button type="button" className="icon-btn" aria-label="Back" title="Back"
                    onClick={guide.back}><ArrowLeft size={17} aria-hidden /></button>
          ) : <BookOpenText className="guide-icon" size={18} aria-hidden />}
          <span className="guide-kicker">{place?.section ? place.chapter.title : "Guide"}</span>
          <a className="icon-btn guide-out" href={docsHref(anchor)} target="_blank" rel="noopener"
             aria-label="Open in Docs" title="Open in Docs"><ArrowSquareOut size={17} aria-hidden /></a>
          <button type="button" className="icon-btn" aria-label="Close guide" title="Close (Esc)"
                  onClick={guide.close}><X size={17} aria-hidden /></button>
        </div>
        <h2>{title}</h2>
      </header>
      <div className="guide-body" ref={body}>
        {place ? (
          <Prose markdown={sectionBody(place)} link={(target) => ({
            href: docsHref(target), onClick: () => guide.follow(target),
          })} />
        ) : <p className="muted">This part of the guide was not found. Open <a href="#/docs">Docs</a>.</p>}
      </div>
    </aside>
  );
}
