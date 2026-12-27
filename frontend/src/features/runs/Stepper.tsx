import type { StageState } from "../../api/client";
import { Button } from "../../ui/Button";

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

/** The mark inside the circle of a stage: the shape says the state, the colour and the label repeat it. */
const GLYPH: Record<string, string> = {
  validated: "✓",
  stale: "↻",
  failed: "!",
  locked: "🔒︎",
  skipped: "–",
};

/** States that ask for an action or give a progress: only these show their text under the name. */
const TEXT_SHOWN = new Set(["stale", "failed", "running"]);

/**
 * The validation stages of a run, in order: one circle per stage on a continuous line, the name below (#226).
 * A locked stage cannot be opened and says which stage to validate first; the others can be looked at at any
 * time. The stage shown is marked with aria-current. The state is never given by the colour alone: shape,
 * colour and the accessible label all say it.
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
        // « Scènes » is never validated (#481): it is ready, or some image is missing.
        const board = stage.stage === "scenes";
        const text =
          (board ? (stage.status === "validated" ? "prête" : stage.status === "ready" ? "à compléter" : null) : null) ??
          STAGE_STATUS_TEXT[stage.status] ??
          stage.status;
        // Done by « Tout faire d'une traite » and not read since (#528): never shown as validated.
        const unread = !!stage.auto && !stage.forced && stage.status === "validated";
        const label = `${index + 1}. ${stage.label} : ${stage.forced ? "validée de force" : unread ? "fait automatiquement, non relu" : text}`;
        const first = stages
          .slice(0, index)
          .find((s) => s.status !== "validated" && s.status !== "skipped" && s.stage !== "scenes");
        const hint = stage.status === "locked" && first ? `Validez d'abord « ${first.label} »` : null;
        const shown = current === stage.stage;
        const progress = stage.stage === "scenes" && stage.status !== "validated" ? stage.detail : stage.status === "running" ? stage.detail : null;
        const extra = stage.forced ? "validée de force" : unread ? "non relu" : TEXT_SHOWN.has(stage.status) || board ? text : null;
        return (
          <li key={stage.stage} className={`step-li step-li-${stage.status}`}>
            <Button
              className={`step-item step-${stage.status}`}
              disabled={stage.status === "locked"}
              aria-current={shown ? "step" : undefined}
              aria-label={label}
              title={hint ?? stage.stale_reason ?? stage.error ?? label}
              onClick={() => onSelect(stage.stage)}
            >
              <span className="step-num" aria-hidden="true">
                {unread ? "A" : (GLYPH[stage.status] ?? "")}
              </span>
              <span className="step-label">{stage.label}</span>
              {progress ? <span className="step-state small">{progress}</span> : extra ? <span className="step-state small">{extra}</span> : null}
            </Button>
          </li>
        );
      })}
    </ol>
  );
}
