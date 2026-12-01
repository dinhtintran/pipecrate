import { BookOpenText, Question } from "@phosphor-icons/react";
import { useSyncExternalStore } from "react";
import "./guide-shell.css";

/**
 * The guide panel's state: the anchors it has shown, newest last. Buttons start a new trail;
 * links inside the panel add to it, and Back returns along it.
 */
let trail: string[] = [];
const listeners = new Set<() => void>();

function set(next: string[]) {
  trail = next;
  listeners.forEach((listener) => listener());
}

export const guide = {
  open: (anchor: string) => set([anchor]),
  follow: (anchor: string) => set([...trail, anchor]),
  back: () => set(trail.slice(0, -1)),
  close: () => set([]),
};

export function useGuideTrail(): string[] {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => trail);
}

/** Opens the guide next to the page, at `anchor` (a heading id in docs/guide). */
export function GuideButton({ anchor, label = "Setup guide", variant = "button" }: {
  anchor: string;
  label?: string;
  variant?: "button" | "link";
}) {
  const current = useGuideTrail();
  const open = current[current.length - 1] === anchor;
  if (variant === "link") {
    return (
      <button type="button" className="guide-link" aria-expanded={open}
              aria-controls="guide-panel" onClick={() => guide.open(anchor)}>
        <Question size={14} aria-hidden />{label}
      </button>
    );
  }
  return (
    <button type="button" className="guide-btn" aria-expanded={open} aria-controls="guide-panel"
            onClick={() => (open ? guide.close() : guide.open(anchor))}>
      <BookOpenText size={16} aria-hidden />{label}
    </button>
  );
}
