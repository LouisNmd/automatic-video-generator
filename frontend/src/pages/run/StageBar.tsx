import { hasBoard } from "../../components/SceneBoard";
import { QualityPanel } from "../../components/QualityPanel";
import { STAGE_STATUS_TEXT, Stepper } from "../../components/Stepper";
import { StepBadges } from "../../components/StepBadges";
import { SavedNotice } from "../../components/Editors";
import { formatUsd } from "../../format";
import { sceneWord } from "./shared";
import type { RunCtx } from "./useRun";

/** The frame above the stages: stepper, title and buttons of the stage shown, other actions, notices. */
export function StageBar({ r }: { r: RunCtx }) {
  const { detail, stages, currentState, current, nextStage, nextCost, manualNext, canValidate, canRun, busy, inBoard } = r;
  return (
    <section className="card actions-bar" aria-label="Étape en cours">
      {stages.length ? (
        <Stepper stages={r.viewStages} current={r.viewCurrent} onSelect={(name) => void r.go(name === "scenes" ? "keyframes" : name)} />
      ) : (
        <StepBadges steps={detail.steps ?? {}} />
      )}
      {r.legacy && r.detail && hasBoard(r.detail) ? (
        <p className="small">
          <button type="button" className="link" onClick={() => r.setLegacy(false)}>
            Revenir au tableau de scènes
          </button>
        </p>
      ) : null}
      {currentState ? (
        <div className="stage-head">
          <h3>
            {r.viewStageTitle}{" "}
            <span className={`pill stage-${currentState.status}`}>{STAGE_STATUS_TEXT[currentState.status] ?? currentState.status}</span>
          </h3>
          {currentState.status === "stale" ? <p className="warn small">À revalider : {currentState.stale_reason}</p> : null}
          {currentState.status === "validated" ? (
            <p className="small muted">Cette étape est validée. Si vous la modifiez, les étapes suivantes concernées devront être revalidées.</p>
          ) : null}
          {currentState.status === "locked" ? <p className="small muted">Validez d'abord l'étape précédente.</p> : null}
          {currentState.error ? <p className="error small">{currentState.error}</p> : null}
          <div className="actions" hidden={inBoard}>
            {canValidate && current !== "clips" ? (
              <button className="primary" disabled={busy} onClick={() => void r.validateCurrent(false)}>
                {nextStage === "clips"
                  ? "Valider et choisir les scènes à animer"
                  : nextStage === "hook"
                    ? "Valider et choisir l'accroche"
                    : nextStage
                      ? "Valider et continuer"
                      : "Valider"}
                {!manualNext && nextCost?.paid ? ` · ${formatUsd(nextCost.usd_high)}` : ""}
              </button>
            ) : null}
            {canValidate && current === "factcheck" && (detail.factcheck?.false_count ?? 0) > 0 ? (
              <>
                <button disabled={busy} onClick={() => void r.validateCurrent(true)}>
                  Maintenir le texte et continuer
                </button>
                <button disabled={busy} onClick={() => void r.go("script")}>
                  Corriger le script
                </button>
              </>
            ) : null}
            {canRun && current && current !== "clips" && current !== "assemble" && current !== "hook" ? (
              <button disabled={busy} onClick={() => void r.runStage(current)}>
                {currentState.status === "ready" ? "Lancer" : "Relancer"}
              </button>
            ) : null}
          </div>
          <QualityPanel warnings={detail.quality ?? []} stage={current} />
        </div>
      ) : null}
      <details className="advanced">
        <summary className="small">Autres actions</summary>
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => void r.runAction({ action: "resume" }, "Reprendre")}>
            Reprendre
          </button>
          <button
            disabled={busy || r.chosen.length === 0 || !r.model?.key_set}
            onClick={() => void r.runAction({ action: "animate", model: r.model?.id }, `Animer ${sceneWord(r.chosen.length)}`)}
          >
            Animer {sceneWord(r.chosen.length)}
          </button>
          <button disabled={busy} onClick={() => void r.runAction({ action: "assemble" }, "Assembler la vidéo")}>
            Assembler
          </button>
          {busy && !r.jobId ? <span className="muted small">Une autre commande travaille sur ce run.</span> : null}
        </div>
        <p className="small muted">
          Reprendre applique vos corrections (seul ce qui a changé est refait) ; Animer fait les clips des scènes cochées (payant) ;
          Assembler anime les scènes cochées si besoin puis monte la vidéo : les autres restent des images fixes.
        </p>
      </details>
      {r.actionError ? <p className="error small">{r.actionError}</p> : null}
      {r.notice ? <p className="warn small">{r.notice}</p> : null}
      <SavedNotice saved={r.saved} />
    </section>
  );
}
