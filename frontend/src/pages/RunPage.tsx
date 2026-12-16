import { JobPanel } from "../components/JobPanel";
import { api, json } from "../api/client";
import { formatDate } from "../format";
import { AssembleStage } from "./run/AssembleStage";
import { CastStage } from "./run/CastStage";
import { FactcheckStage } from "./run/FactcheckStage";
import { HookStage } from "./run/HookStage";
import { PublishStage } from "./run/PublishStage";
import { ScenesStage } from "./run/ScenesStage";
import { ScriptStage } from "./run/ScriptStage";
import { StageBar } from "./run/StageBar";
import { SummaryCard } from "./run/SummaryCard";
import { VoiceStage } from "./run/VoiceStage";
import { useRun, type RunCtx } from "./run/useRun";

/**
 * The « Vidéo » page (#225): a frame (header, stage bar, task, summary) and one component per stage. Only the
 * stage shown is mounted; what is shared, and the drafts that must survive a change of stage, live in `useRun`.
 */
export function RunPage({ id, stage }: { id: string; stage?: string }) {
  const run = useRun(id, stage);
  if (run.error) return <p className="error">{run.error}</p>;
  if (!run.detail) return <p className="muted">Chargement…</p>;
  const r = run as RunCtx;
  const { detail } = r;
  return (
    <article className="run-page">
      <p>
        <a href="#/">← Vidéos</a>
      </p>
      <header className="page-header">
        <div>
          <h2>{detail.title || detail.topic || detail.id}</h2>
          <p className="muted">
            {detail.topic} · {formatDate(detail.created_at)} · <code>{detail.id}</code>
          </p>
        </div>
        <button onClick={() => api("/api/app/open", json("POST", { run: detail.id }))}>Ouvrir dans le Finder</button>
      </header>
      <StageBar r={r} />
      {r.jobId ? (
        <JobPanel
          key={r.jobId}
          jobId={r.jobId}
          onOpenScene={(index) => r.setFocusScene({ index, seq: Date.now() })}
          onEnd={(finished) => {
            r.setJobRunning(false);
            const motions = (finished.result as { motions?: Record<string, string> } | null)?.motions;
            if (r.rewriting !== null && motions?.[String(r.rewriting)]) {
              r.setProposal({ scene: r.rewriting, motion: motions[String(r.rewriting)], seq: Date.now() });
            }
            r.setRewriting(null);
            r.load();
          }}
          onResume={(accept) =>
            void r.runAction(
              { action: "resume", accept_factcheck: accept },
              accept ? "Maintenir le texte malgré la vérification" : "Reprendre",
              accept ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
            )
          }
        />
      ) : null}
      <SummaryCard r={r} />
      <AssembleStage r={r} />
      <FactcheckStage r={r} />
      <HookStage r={r} />
      <VoiceStage r={r} />
      <CastStage r={r} />
      <ScenesStage r={r} />
      <ScriptStage r={r} />
      <PublishStage r={r} />
    </article>
  );
}
