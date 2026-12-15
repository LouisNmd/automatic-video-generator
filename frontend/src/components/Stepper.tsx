import type { StageState } from "../api/client";

/** Status of a stage in words: the state is never given by colour alone. */
export const STAGE_STATUS_TEXT: Record<string, string> = {
  validated: "validée",
  to_validate: "à valider",
  stale: "à revalider",
  running: "en cours",
  failed: "en échec",
  ready: "prête",
  locked: "verrouillée",
  skipped: "sans objet",
};

/**
 * The validation stages of a run, in order. A locked stage cannot be opened; the others can be looked at
 * at any time. The current stage is marked with aria-current.
 */
export function Stepper({
  stages,
  current,
  onSelect,
}: {
  stages: StageState[];
  current: string | null;
  onSelect: (stage: string) => void;
}) {
  return (
    <ol className="stepper" aria-label="Étapes de la vidéo">
      {stages.map((stage, index) => {
        const text = STAGE_STATUS_TEXT[stage.status] ?? stage.status;
        const label = `${index + 1}. ${stage.label} : ${text}`;
        return (
          <li key={stage.stage}>
            <button
              type="button"
              className={`step-item step-${stage.status}`}
              disabled={stage.status === "locked"}
              aria-current={current === stage.stage ? "step" : undefined}
              aria-label={label}
              title={stage.stale_reason ?? stage.error ?? label}
              onClick={() => onSelect(stage.stage)}
            >
              <span className="step-num" aria-hidden="true">
                {stage.status === "validated" ? "✓" : index + 1}
              </span>
              <span className="step-label">{stage.label}</span>
              <span className="step-state">{text}</span>
              {stage.status === "running" && stage.detail ? <span className="step-progress small">{stage.detail}</span> : null}
            </button>
          </li>
        );
      })}
    </ol>
  );
}
