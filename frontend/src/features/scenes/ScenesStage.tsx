import { LayersReview } from "./LayersReview";
import { HistoryClear } from "../../shared/HistoryClear";
import { SceneBoard } from "./SceneBoard";
import { AssemblyNotes } from "../../shared/AssemblyNotes";
import type { RunCtx } from "../../shared/useRun";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { ShotsPanel } from "./ShotsPanel";
import { Panel } from "../../ui/Panel";

/** « Scènes » (stages `keyframes` and `clips`): the scene board, or why it is not there yet. */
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
      ? `Dessin des images… ${info.count.done} sur ${info.count.total}`
      : info.phase === "compose"
        ? "Composition…"
        : info.phase === "preview"
          ? "Aperçu…"
          : null;
  if (!r.inBoard) return null;
  const before = r.scenesBlocker;
  const goBefore = before ? (
    <Button size="small" onClick={() => r.go(before.stage)}>
      Aller à l'étape « {before.label} »
    </Button>
  ) : null;
  if (r.showBoard) {
    return (
      <>
        {r.castPending ? (
          <p className="warn small" role="note">
            Personnages à valider : les scènes restent consultables. {goBefore}
          </p>
        ) : null}
        <AssemblyNotes readiness={r.detail.readiness} onOpenScene={r.setSceneIndex} />
        <Disclosure title="Idées d'images">
          <ShotsPanel
            run={r.detail.id}
            refresh={r.detail}
            disabled={r.busy}
            working={r.working("shots")}
            onJob={(job) => r.followJob(job)}
            onSaved={() => r.load()}
          />
        </Disclosure>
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
          onRewrite={(scene, hint) => r.rewriteMotion(scene, hint)}
          models={r.models}
          reload={r.load}
          onError={r.setActionError}
          onJob={(job) => r.followJob(job)}
          onModels={() => r.loadModels()}
          drawing={drawing}
          drawingActive={r.working("visuals")}
          layerStatus={layerStatus}
          taskText={taskText}
          selected={r.sceneIndex}
          onSelect={r.setSceneIndex}
          sheet={r.sheet}
          onSheet={r.setSheet}
          onValidate={() => r.assembleFromBoard()}
          diagram={r.diagram}
          onDiagram={r.setDiagram}
        />
        <HistoryClear run={r.detail.id} busy={r.busy} refresh={r.detail} onDone={r.load} onError={r.setActionError} />
      </>
    );
  }
  const scenes = r.detail.scenes ?? [];
  return (
    <Panel title="Scènes" level={3} role="note">
      {scenes.length > 0 && !r.boardMode ? (
        <p>
          Cette vidéo est trop ancienne pour le tableau de scènes : elle reste lisible, mais ne peut plus être modifiée
          ici.
        </p>
      ) : (
        <p>
          {before ? `Validez d'abord « ${before.label} ». ` : "Les scènes arrivent avec le script. "}
          {goBefore}
        </p>
      )}
    </Panel>
  );
}
