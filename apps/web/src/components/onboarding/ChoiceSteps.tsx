import type { ModuleInfo } from "../../types";
import { INDUSTRIES, type Option, SOURCE_GROUPS, WAREHOUSES } from "./catalog";
import type { Draft } from "./draft";
import { OptionCard } from "./OptionCard";

export function IndustryStep({ draft, update }: {
  draft: Draft; update: (patch: Partial<Draft>) => void;
}) {
  return (
    <div className="opt-grid">
      {INDUSTRIES.map((o) => (
        <OptionCard key={o.id} option={o} name="industry" selected={draft.industry === o.id}
                    onSelect={() => update({ industry: o.id })} />
      ))}
    </div>
  );
}

export function WarehouseStep({ draft, modules, update }: {
  draft: Draft; modules: ModuleInfo[]; update: (patch: Partial<Draft>) => void;
}) {
  const known = new Set(modules.map((m) => m.id));
  const available = (o: Option) => (o.modules ?? []).every((id) => known.has(id));
  return (
    <div className="opt-grid">
      {WAREHOUSES.map((o) => (
        <OptionCard key={o.id} option={o} name="warehouse" selected={draft.warehouse === o.id}
                    disabled={!o.soon && !available(o)}
                    // Changing the warehouse resets edited config: presets differ per choice.
                    onSelect={() => update({ warehouse: o.id, config: {} })} />
      ))}
    </div>
  );
}

export function SourcesStep({ draft, modules, update }: {
  draft: Draft; modules: ModuleInfo[]; update: (patch: Partial<Draft>) => void;
}) {
  // Ingestion modules from the registry become selectable automatically when they ship.
  const shipped: Option[] = modules.filter((m) => m.category === "ingestion").map((m) => ({
    id: m.id, title: m.displayName, description: m.description, tone: "blue",
    mark: m.displayName.slice(0, 2).toUpperCase(),
  }));
  const toggle = (id: string) => update({
    sources: draft.sources.includes(id)
      ? draft.sources.filter((s) => s !== id) : [...draft.sources, id] });
  return (
    <div className="stack">
      <div className="note">
        <strong>Sources are added in the PipeCrate App</strong>, the web app included in every
        project, once the platform is running. PostgreSQL and MySQL work today; the rest are on
        the way. Nothing to choose here: continue to the next step.
      </div>
      {shipped.length > 0 && (
        <section>
          <h4 className="group-title">Available</h4>
          <div className="opt-grid">
            {shipped.map((o) => (
              <OptionCard key={o.id} option={o} name="sources" multi
                          selected={draft.sources.includes(o.id)} onSelect={() => toggle(o.id)} />
            ))}
          </div>
        </section>
      )}
      {SOURCE_GROUPS.map((g) => (
        <section key={g.title}>
          <h4 className="group-title">{g.title}</h4>
          <div className="opt-grid compact">
            {g.sources.map((o) => (
              <OptionCard key={o.id} option={o} name="sources" multi selected={false}
                          onSelect={() => undefined} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
