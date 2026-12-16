import { SceneBoard } from "../../components/SceneBoard";
import type { RunCtx } from "./useRun";

/** « Scènes » (stages `keyframes` and `clips`): the scene board, or a message for a run too old to have one. */
export function ScenesStage({ r }: { r: RunCtx }) {
  if (r.inBoard) {
    return (
      <SceneBoard
        detail={r.detail}
        busy={r.busy}
        models={r.models}
        reload={r.load}
        onError={r.setActionError}
        onJob={(job) => r.followJob(job)}
        onModels={() => void r.loadModels()}
        focusScene={r.focusScene}
      />
    );
  }
  if (!r.boardMode && (r.current === "keyframes" || r.current === "clips")) {
    return (
      <section className="card" role="note">
        <h3>Scènes</h3>
        <p>Cette vidéo est trop ancienne pour le tableau de scènes : elle reste lisible, mais ne peut plus être modifiée ici.</p>
      </section>
    );
  }
  return null;
}
