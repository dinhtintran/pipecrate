import { useEffect, useState } from "react";
import { api } from "../../api";
import type { FolderCheck, ModuleInfo } from "../../types";
import { ErrorBanner } from "../common";
import { IndustryStep, SourcesStep, WarehouseStep } from "./ChoiceSteps";
import { ConfigureStep } from "./ConfigureStep";
import { type Draft, EMPTY_DRAFT, folderReady, ID_RE, targetFolder } from "./draft";
import { ReviewStep } from "./ReviewStep";
import { WorkspaceStep } from "./WorkspaceStep";

const STEPS = [
  { label: "Workspace", title: "Where should the project live?",
    hint: "PipeCrate writes pipecrate.yaml into this folder and generates the project there." },
  { label: "Industry", title: "What kind of business is this for?", optional: true,
    hint: "Optional. It helps PipeCrate suggest starter sources and models later." },
  { label: "Warehouse", title: "Where should your data land?",
    hint: "Sources load into it, and your models and BI tools read from it." },
  { label: "Sources", title: "Which data do you want to bring in?", optional: true,
    hint: "Pick the systems to load data from. You can add more at any time." },
  { label: "Configure", title: "Fine-tune the services",
    hint: "Ports, buckets and databases. Every field has a working default." },
  { label: "Review", title: "Check everything, then create",
    hint: "Nothing runs until you start the platform from the project page." },
];

export function Onboarding({ modules, onCreated, onOpen }: {
  modules: ModuleInfo[]; onCreated: () => void; onOpen: (id: string, step: string) => void;
}) {
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [step, setStep] = useState(0);
  const [reached, setReached] = useState(0);
  const [locked, setLocked] = useState(false);
  const [check, setCheck] = useState<FolderCheck | null>(null);
  const [error, setError] = useState<unknown>(null);
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const target = targetFolder(draft);

  useEffect(() => {
    setCheck(null);
    if (!target) return;
    const timer = window.setTimeout(() => {
      api.checkFolder(target).then(setCheck).catch(setError);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [target]);

  const valid = [
    ID_RE.test(draft.name) && folderReady(draft, check),
    true,
    draft.warehouse !== null,
    true,
    true,
    true,
  ];
  // A step is reachable when every step before it is valid.
  const canOpen = (i: number) => !locked && i <= reached && valid.slice(0, i).every(Boolean);
  const go = (i: number) => {
    setStep(i);
    setReached((r) => Math.max(r, i));
  };
  const meta = locked
    ? { ...STEPS[step], title: "All set", hint: "Next: start the platform and load some data." }
    : STEPS[step];

  return (
    <div className="onboarding">
      <ol className="progress" aria-label="Setup steps">
        {STEPS.map((s, i) => {
          const state = i < step || (locked && i <= step) ? "done" : i === step ? "current" : "todo";
          return (
            <li key={s.label} className={`progress-step ${state}`}>
              <button className="progress-btn" disabled={!canOpen(i) || i === step}
                      aria-current={i === step ? "step" : undefined} onClick={() => go(i)}>
                <span className="progress-bar" aria-hidden />
                <span className="progress-label">
                  <span className="progress-num">{state === "done" ? "✓" : String(i + 1).padStart(2, "0")}</span>
                  {s.label}
                </span>
              </button>
            </li>
          );
        })}
      </ol>

      <section className="wizard card">
        <header className="wizard-head">
          <span className="eyebrow">Step {step + 1} of {STEPS.length}
            {meta.optional && " · optional"}</span>
          <h1>{meta.title}</h1>
          <p className="muted">{meta.hint}</p>
        </header>
        <ErrorBanner error={error} onClose={() => setError(null)} />

        {step === 0 && <WorkspaceStep draft={draft} check={check} update={update} />}
        {step === 1 && <IndustryStep draft={draft} update={update} />}
        {step === 2 && <WarehouseStep draft={draft} modules={modules} update={update} />}
        {step === 3 && <SourcesStep draft={draft} modules={modules} update={update} />}
        {step === 4 && <ConfigureStep draft={draft} modules={modules} update={update} />}
        {step === 5 && (
          <ReviewStep draft={draft} modules={modules} onEdit={go} onOpen={onOpen}
                      onBack={() => go(4)}
                      onCreated={() => { setLocked(true); onCreated(); }} />
        )}

        {step < 5 && (
          <footer className="wizard-foot">
            <button disabled={step === 0} onClick={() => go(step - 1)}>Back</button>
            <span className="grow" />
            {meta.optional && (
              <button className="link" onClick={() => {
                if (step === 1) update({ industry: null });
                if (step === 3) update({ sources: [] });
                go(step + 1);
              }}>Skip</button>
            )}
            <button className="primary" disabled={!valid[step]} onClick={() => go(step + 1)}>
              Continue
            </button>
          </footer>
        )}
      </section>
    </div>
  );
}
