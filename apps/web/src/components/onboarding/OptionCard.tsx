import type { Option } from "./catalog";

/** A selectable tile. `multi` renders a checkbox, otherwise a radio. */
export function OptionCard({ option, selected, disabled, multi, name, onSelect }: {
  option: Option; selected: boolean; disabled?: boolean; multi?: boolean; name: string;
  onSelect: () => void;
}) {
  const off = disabled || option.soon || option.ready;
  return (
    <label className={`opt ${selected ? "on" : ""} ${off ? (option.ready ? "info" : "off") : ""}`}>
      <input type={multi ? "checkbox" : "radio"} name={name} className="sr-only"
             checked={selected} disabled={off} onChange={onSelect} />
      <span className="opt-top">
        <span className={`mark tone-${option.tone}`} aria-hidden>{option.mark}</span>
        <span className="opt-flags">
          {option.recommended && <span className="flag flag-rec">Recommended</span>}
          {option.soon && <span className="flag">Coming soon</span>}
          {option.ready && <span className="flag flag-ready">Ready in the app</span>}
          {!option.soon && !option.ready && <span className={`tick ${multi ? "square" : ""}`} aria-hidden />}
        </span>
      </span>
      <span className="opt-title">{option.title}</span>
      {option.subtitle && <span className="opt-sub">{option.subtitle}</span>}
      <span className="opt-desc">{option.description}</span>
    </label>
  );
}
