import { Spinner } from "../ui/Spinner";
import { DraftsContext } from "../shared/drafts";
import type { PlanProposal } from "../shared/board";
import { JobPanel } from "../shared/JobPanel";
import { ActionBar } from "../features/runs/ActionBar";
import { AutoBanner } from "../features/runs/AutoBanner";
import { AssembleStage } from "../features/montage/AssembleStage";
import { CastStage } from "../features/cast/CastStage";
import { FactcheckStage } from "../features/factcheck/FactcheckStage";
import { HookStage } from "../features/hook/HookStage";
import { MoodStage } from "../features/scenes/MoodStage";
import { PublishStage } from "../features/publish/PublishStage";
import { ScenesStage } from "../features/scenes/ScenesStage";
import { ScriptStage } from "../features/script/ScriptStage";
import { StageBar } from "../features/runs/StageBar";
import { RunHeader } from "../features/runs/RunHeader";
import { VoiceStage } from "../features/voice/VoiceStage";
import { useRun, type RunCtx } from "../shared/useRun";

/**
 * The « Vidéo » page (#225): a frame (header, stage bar, task, summary) and one component per stage. Only the
 * stage shown is mounted; what is shared, and the drafts that must survive a change of stage, live in `useRun`.
 */
export function RunPage({ id, stage, scene }: { id: string; stage?: string; scene?: number }) {
  const run = useRun(id, stage, scene);
  if (run.error) return <p className="error">{run.error}</p>;
  if (!run.detail) return <p className="muted"><Spinner>Chargement…</Spinner></p>;
  const r = run as RunCtx;
  return (
    <DraftsContext.Provider value={r.drafts}>
    <article className="run-page">
      <RunHeader r={r} />
      <AutoBanner r={r} />
      <StageBar r={r} />
      <div className="job-slot">
      {r.jobId ? (
        <JobPanel
          key={r.jobId}
          onInfo={r.setJobInfo}
          jobId={r.jobId}
          onOpenScene={(index) => r.setFocusScene({ index, seq: Date.now() })}
          onEnd={(finished) => {
            r.setJobRunning(false);
            const motions = (finished.result as { motions?: Record<string, string> } | null)?.motions;
            if (r.rewriting !== null && motions?.[String(r.rewriting)]) {
              const french = (finished.result as { motions_fr?: Record<string, string> }).motions_fr?.[String(r.rewriting)];
              r.setProposal({ scene: r.rewriting, motion: motions[String(r.rewriting)], motion_fr: french, seq: Date.now() });
            }
            r.setRewriting(null);
            // The chain is over while this video is on screen: its « Publication » opens (#528). Never otherwise.
            const chain = finished.command?.[0] === "auto" || finished.command?.includes("--auto");
            if (chain && finished.status === "done") void r.go("publish");
            const planned = finished.result as ({ scene?: number; shot?: unknown } & object) | null;
            if (planned?.shot) r.setPlanProposal({ ...(planned as Omit<PlanProposal, "seq">), seq: Date.now() });
            r.load();
          }}
          onResume={(accept) =>
            r.runAction(
              { action: "resume", accept_factcheck: accept },
              accept ? "Maintenir le texte malgré la vérification" : "Reprendre",
              accept ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
            )
          }
        />
      ) : null}
      </div>
      <AssembleStage r={r} />
      <FactcheckStage r={r} />
      <HookStage r={r} />
      <VoiceStage r={r} />
      <MoodStage r={r} />
      <CastStage r={r} />
      <ScenesStage r={r} />
      <ScriptStage r={r} />
      <PublishStage r={r} />
      <ActionBar r={r} />
    </article>
    </DraftsContext.Provider>
  );
}
