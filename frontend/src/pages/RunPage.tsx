import { Spinner } from "../ui/Spinner";
import { DraftsContext } from "../components/drafts";
import type { PlanProposal } from "../components/SceneStructure";
import { JobPanel } from "../components/JobPanel";
import { ActionBar } from "./run/ActionBar";
import { AssembleStage } from "./run/AssembleStage";
import { CastStage } from "./run/CastStage";
import { FactcheckStage } from "./run/FactcheckStage";
import { HookStage } from "./run/HookStage";
import { MoodStage } from "./run/MoodStage";
import { PublishStage } from "./run/PublishStage";
import { ScenesStage } from "./run/ScenesStage";
import { ScriptStage } from "./run/ScriptStage";
import { StageBar } from "./run/StageBar";
import { RunHeader } from "./run/RunHeader";
import { VoiceStage } from "./run/VoiceStage";
import { useRun, type RunCtx } from "./run/useRun";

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
              r.setProposal({ scene: r.rewriting, motion: motions[String(r.rewriting)], seq: Date.now() });
            }
            r.setRewriting(null);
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
