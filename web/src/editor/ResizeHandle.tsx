import { type PointerEvent, useState } from "react";

/** A height the person can drag, remembered in this browser. */
export function useStoredHeight(key: string, initial: number, min: number) {
  const [height, setHeight] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(key));
      return saved >= min ? saved : initial;
    } catch { return initial; }
  });
  const set = (value: number) => {
    const next = Math.round(Math.max(min, Math.min(value, window.innerHeight * 0.8)));
    setHeight(next);
    try { localStorage.setItem(key, String(next)); } catch { /* private mode */ }
  };
  return [height, set] as const;
}

/** A bar under a panel; dragging it changes the panel's height. */
export function ResizeHandle({ height, onResize, label }: {
  height: number;
  onResize: (height: number) => void;
  label: string;
}) {
  function start(event: PointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const from = event.clientY;
    const el = event.currentTarget;
    el.setPointerCapture(event.pointerId);
    const move = (e: globalThis.PointerEvent) => onResize(height + e.clientY - from);
    const stop = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", stop);
      el.removeEventListener("pointercancel", stop);
      document.body.classList.remove("resizing");
    };
    document.body.classList.add("resizing");
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", stop);
    el.addEventListener("pointercancel", stop);
  }
  return (
    <div className="resize-handle" role="separator" aria-orientation="horizontal"
         aria-label={label} aria-valuenow={height} tabIndex={0} onPointerDown={start}
         onKeyDown={(e) => {
           if (e.key === "ArrowUp") { e.preventDefault(); onResize(height - 24); }
           if (e.key === "ArrowDown") { e.preventDefault(); onResize(height + 24); }
         }} />
  );
}
