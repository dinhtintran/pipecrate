/** A dropdown in the app's own style, in place of the browser's <select> (whose list the
 * operating system draws). Keyboard: arrows, Home/End, Enter or Space, Escape, and typing
 * jumps to an option; long lists get a search box. The list is drawn over the page, so a
 * table or card with hidden overflow does not cut it off. */
import { CaretDown, Check, MagnifyingGlass } from "@phosphor-icons/react";
import {
  type KeyboardEvent, type ReactNode, useEffect, useId, useLayoutEffect, useMemo, useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

export interface SelectOption {
  value: string;
  label: string;
  /** Shown faintly at the right, e.g. a column type. */
  hint?: string;
  disabled?: boolean;
  icon?: ReactNode;
}
export interface SelectGroup { label: string; options: SelectOption[] }
type Item = SelectOption | SelectGroup;
const isGroup = (item: Item): item is SelectGroup => "options" in item;

const SEARCH_FROM = 12; // options; longer lists get a search box

export function Select({ value, onChange, options, placeholder = "Choose…", disabled, className,
                         ariaLabel, title, searchable, id, display }: {
  value: string;
  onChange: (value: string) => void;
  options: Item[];
  /** Shown when no option has the value. */
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  ariaLabel?: string;
  title?: string;
  /** Default: on for lists of 12 options or more. */
  searchable?: boolean;
  id?: string;
  /** Text on the button instead of the chosen option's label. */
  display?: string;
}) {
  const listId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(-1);
  const [place, setPlace] = useState<{ left: number; top: number; width: number; up: boolean;
                                        max: number } | null>(null);
  const typed = useRef({ text: "", at: 0 });

  const flat = useMemo(() => options.flatMap((item) => (isGroup(item) ? item.options : [item])),
                       [options]);
  const selected = flat.find((o) => o.value === value);
  const search = searchable ?? flat.length >= SEARCH_FROM;
  const q = query.trim().toLowerCase();
  const shown = useMemo(() => (q ? flat.filter((o) => o.label.toLowerCase().includes(q)
    || o.hint?.toLowerCase().includes(q)) : flat), [flat, q]);

  function measure() {
    const box = trigger.current?.getBoundingClientRect();
    if (!box) return;
    const below = window.innerHeight - box.bottom - 12;
    const above = box.top - 12;
    const up = below < 220 && above > below;
    setPlace({ left: Math.min(box.left, window.innerWidth - Math.max(box.width, 200) - 8),
               top: up ? box.top - 4 : box.bottom + 4, width: box.width, up,
               max: Math.min(320, up ? above : below) });
  }

  function show() {
    if (disabled) return;
    measure();
    setQuery("");
    setActive(Math.max(0, flat.findIndex((o) => o.value === value)));
    setOpen(true);
  }
  function close(focus = true) {
    setOpen(false);
    if (focus) trigger.current?.focus();
  }
  function choose(option: SelectOption | undefined) {
    if (!option || option.disabled) return;
    if (option.value !== value) onChange(option.value);
    close();
  }

  useLayoutEffect(() => { if (open) measure(); }, [open]);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!list.current?.contains(target) && !trigger.current?.contains(target)) close(false);
    };
    const follow = (event: Event) => {
      if (list.current?.contains(event.target as Node)) return; // scrolling the list itself
      measure();
    };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", follow);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", follow);
    };
  }, [open]);
  // Keep the active option in view.
  useEffect(() => {
    if (!open || active < 0) return;
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);
  useEffect(() => { setActive(shown.length ? 0 : -1); }, [q]); // eslint-disable-line

  /** The next enabled option from `from` in `step` direction, within the shown options. */
  function step(from: number, by: number) {
    for (let i = from + by; i >= 0 && i < shown.length; i += by) {
      if (!shown[i].disabled) return i;
    }
    return from;
  }
  /** Typing a word jumps to the first option that starts with it, like a native select. */
  function typeAhead(key: string): number {
    const now = Date.now();
    typed.current = { text: (now - typed.current.at < 700 ? typed.current.text : "") + key,
                      at: now };
    const text = typed.current.text.toLowerCase();
    return shown.findIndex((o) => !o.disabled && o.label.toLowerCase().startsWith(text));
  }

  function onKey(event: KeyboardEvent) {
    const key = event.key;
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(key)) {
        event.preventDefault();
        show();
      } else if (key.length === 1 && !event.metaKey && !event.ctrlKey && !search) {
        const hit = typeAhead(key);
        if (hit >= 0) onChange(shown[hit].value);
      }
      return;
    }
    if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => step(i < 0 ? (key === "ArrowDown" ? -1 : shown.length) : i,
                            key === "ArrowDown" ? 1 : -1));
    } else if (key === "Home" || key === "End") {
      event.preventDefault();
      setActive(key === "Home" ? step(-1, 1) : step(shown.length, -1));
    } else if (key === "Enter" || (key === " " && !search)) {
      event.preventDefault();
      choose(shown[active]);
    } else if (key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (key === "Tab") {
      if (search) event.preventDefault(); // the search box sits outside the page's tab order
      close(search);
    } else if (key.length === 1 && !search && !event.metaKey && !event.ctrlKey) {
      const hit = typeAhead(key);
      if (hit >= 0) setActive(hit);
    }
  }

  const optionId = (i: number) => `${listId}-o${i}`;
  let index = -1;
  const renderOption = (option: SelectOption) => {
    const i = ++index;
    const isSelected = option.value === value;
    return (
      <div key={`${option.value}-${i}`} id={optionId(i)} role="option" data-index={i}
           aria-selected={isSelected} aria-disabled={option.disabled || undefined}
           className={`select-option${i === active ? " active" : ""}${isSelected ? " selected" : ""}`}
           onPointerMove={() => { if (!option.disabled && i !== active) setActive(i); }}
           onClick={() => choose(option)}>
        <span className="select-check" aria-hidden>{isSelected && <Check size={14} weight="bold" />}</span>
        {option.icon}
        <span className="select-label">{option.label}</span>
        {option.hint && <span className="select-hint">{option.hint}</span>}
      </div>
    );
  };
  // Groups are kept when nothing is searched; a search shows one flat list of matches.
  const body = q ? shown.map(renderOption)
    : options.map((item) => (isGroup(item) ? (
      <div key={`g-${item.label}`} role="group" aria-label={item.label}>
        <div className="select-group">{item.label}</div>
        {item.options.map(renderOption)}
      </div>
    ) : renderOption(item)));

  return (
    <>
      <button ref={trigger} type="button" id={id} role="combobox" title={title}
              className={`select${open ? " open" : ""}${selected && !display ? "" : " empty"} ${className ?? ""}`}
              aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined}
              aria-label={ariaLabel} disabled={disabled}
              aria-activedescendant={open && !search && active >= 0 ? optionId(active) : undefined}
              onClick={() => (open ? close() : show())} onKeyDown={onKey}>
        {!display && selected?.icon}
        <span className="select-value">{display ?? selected?.label ?? placeholder}</span>
        <CaretDown size={13} weight="bold" className="select-caret" aria-hidden />
      </button>
      {open && place && createPortal(
        <div ref={list} className={`select-pop${place.up ? " up" : ""}`}
             style={{ left: place.left, top: place.up ? undefined : place.top,
                      bottom: place.up ? window.innerHeight - place.top : undefined,
                      minWidth: Math.max(place.width, 180), maxHeight: place.max }}>
          {search && (
            <label className="select-search">
              <MagnifyingGlass size={14} aria-hidden />
              <input autoFocus value={query} placeholder="Search" aria-label="Search options"
                     aria-controls={listId} role="searchbox"
                     aria-activedescendant={active >= 0 ? optionId(active) : undefined}
                     onChange={(e) => setQuery(e.target.value)} onKeyDown={onKey} />
            </label>
          )}
          <div id={listId} role="listbox" aria-label={ariaLabel} className="select-list"
               tabIndex={-1}>
            {body}
            {shown.length === 0 && <div className="select-none">No matches</div>}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
