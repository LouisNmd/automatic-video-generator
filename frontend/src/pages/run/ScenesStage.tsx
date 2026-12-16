import { SceneBoard } from "../../components/SceneBoard";
import { LegacyScenes } from "./LegacyScenes";
import type { RunCtx } from "./useRun";

/** « Scènes » (stages `keyframes` and `clips`): the scene board, or the former screens behind « Ancienne vue ». */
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
        onLegacy={() => r.setLegacy(true)}
        focusScene={r.focusScene}
        assembleReady={(r.stages.find((s) => s.stage === "assemble")?.status ?? "locked") !== "locked"}
        onAssemble={() => void r.runStage("assemble").then(() => r.go("assemble"))}
      />
    );
  }
  if (r.boardMode) return null;
  return <LegacyScenes r={r} />;
}
