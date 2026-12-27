import { Stepper } from "./Stepper";
import { SavedNotice } from "../../shared/Editors";
import type { RunCtx } from "../../shared/useRun";

/** The frame above the stages: stepper, state of the stage shown and notices. The buttons are in the fixed `ActionBar` (#227). */
export function StageBar({ r }: { r: RunCtx }) {
  const { stages, currentState } = r;
  return (
    <section className="card actions-bar" aria-label="Étape en cours">
      {stages.length ? (
        <Stepper stages={r.viewStages} current={r.viewCurrent} onSelect={(name) => r.go(name === "scenes" ? "keyframes" : name)} />
      ) : null}
      {currentState ? (
        <div className="stage-head">
          {currentState.status === "stale" ? <p className="warn small">À revalider : {currentState.stale_reason}</p> : null}
          {currentState.status === "validated" ? (
            <p className={currentState.forced ? "warn small" : "small muted"}>
              {currentState.auto && !currentState.forced
                ? "Fait automatiquement, non relu. Relisez, puis « Valider »."
                : currentState.forced
                ? "Cette étape est validée de force : rien n'est réparé, regardez la vidéo avant de la publier."
                : "Cette étape est validée. Si vous la modifiez, les étapes suivantes concernées devront être revalidées."}
            </p>
          ) : null}
          {currentState.status === "locked" && !r.inBoard ? <p className="small muted">Validez d'abord l'étape précédente.</p> : null}
          {currentState.error ? <p className="error small">{currentState.error}</p> : null}
        </div>
      ) : null}
      {r.actionError ? <p className="error small">{r.actionError}</p> : null}
      {r.notice ? <p className="warn small">{r.notice}</p> : null}
      <SavedNotice saved={r.saved} />
    </section>
  );
}
