import { type ComponentType, useEffect, useState } from "react";
import { useGuideTrail } from "./GuideButton";

type Panel = ComponentType<{ trail: string[] }>;
let loaded: Panel | null = null;
let loading: Promise<Panel> | null = null;

/** Fetched once in the background after the app opens, so the first click shows the
 * guide at once instead of an empty panel while the Markdown renderer downloads. */
function load(): Promise<Panel> {
  loading ??= import("./GuidePanel").then((module) => (loaded = module.default));
  return loading;
}

export function GuideSlot() {
  const trail = useGuideTrail();
  const [Panel, setPanel] = useState<Panel | null>(() => loaded);

  useEffect(() => {
    if (Panel) return;
    let live = true;
    const start = () => load().then((p) => { if (live) setPanel(() => p); });
    // Open now if asked; otherwise wait until the page has settled.
    const timer = window.setTimeout(start, trail.length ? 0 : 1500);
    return () => { live = false; window.clearTimeout(timer); };
  }, [Panel, trail.length]);

  if (!trail.length) return null;
  return Panel ? <Panel trail={trail} />
    : <aside className="guide-panel" aria-busy="true" aria-label="Loading the guide" />;
}
