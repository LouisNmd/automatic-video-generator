import { LayersReview } from "../../components/LayersReview";
import { HistoryClear } from "../../components/HistoryClear";
import { SceneBoard } from "../../components/SceneBoard";
import type { RunCtx } from "./useRun";

/** « Scènes » (stages `keyframes` and `clips`): the scene board, or a message for a run too old to have one. */
export function ScenesStage({ r }: { r: RunCtx }) {
  // Key frames drawn right now: the « scene » events of the step `visuals` carry the scene number.
  const drawing = r.working("visuals")
    ? Object.entries(r.jobInfo?.scenes["visuals"] ?? {})
        .filter(([id, status]) => status === "started" && /^\d+$/.test(id))
        .map(([id]) => Number(id))
    : [];
  // The drawings of the running task (« visuals » events with a drawing id) and what it is doing, in words (#272).
  const layerStatus = Object.fromEntries(
    Object.entries(r.jobInfo?.scenes["visuals"] ?? {}).filter(([id]) => !/^\d+$/.test(id)),
  );
  const info = r.jobInfo;
  const taskText = !info?.running
    ? null
    : info.phase === "drawing" && info.count
      ? `Dessin des calques… ${info.count.done} sur ${info.count.total}`
      : info.phase === "compose"
        ? "Composition…"
        : info.phase === "preview"
          ? "Aperçu…"
          : null;
  if (r.inBoard) {
    return (
      <>
        <LayersReview
          run={r.detail.id}
          items={r.detail.layers_review ?? []}
          busy={r.busy}
          reload={r.load}
          onError={r.setActionError}
          onJob={(job) => r.followJob(job)}
        />
        <SceneBoard
          detail={r.detail}
          busy={r.busy}
          proposal={r.proposal}
          onRewrite={(scene, hint) => void r.rewriteMotion(scene, hint)}
          models={r.models}
          reload={r.load}
          onError={r.setActionError}
          onJob={(job) => r.followJob(job)}
          onModels={() => void r.loadModels()}
          drawing={drawing}
          drawingActive={r.working("visuals")}
          layerStatus={layerStatus}
          taskText={taskText}
          selected={r.sceneIndex}
          onSelect={r.setSceneIndex}
          sheet={r.sheet}
          onSheet={r.setSheet}
          onValidate={(index) => void r.validateScene(index)}
        />
        <HistoryClear run={r.detail.id} busy={r.busy} refresh={r.detail} onDone={r.load} onError={r.setActionError} />
      </>
    );
  }
  if (!r.boardMode && (r.current === "keyframes" || r.current === "clips")) {
    return (
      <section className="card" role="note">
        <h3>Scènes</h3>
        <p>
          Cette vidéo est trop ancienne pour le tableau de scènes : elle reste lisible, mais ne peut plus être modifiée
          ici.
        </p>
      </section>
    );
  }
  return null;
}
