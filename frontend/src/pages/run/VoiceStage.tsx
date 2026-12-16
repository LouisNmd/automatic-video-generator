import { Elapsed, WaveLoading } from "../../components/Loading";
import { PreviewPlayer } from "../../components/PreviewPlayer";
import { VoicePlayer } from "./VoicePlayer";
import type { RunCtx } from "./useRun";

/** « Voix »: the voice-over read along; the player is shared with the scene cards through `seek`. */
export function VoiceStage({ r }: { r: RunCtx }) {
  if (!r.shows("voice")) return null;
  return (
    <section className="card loading-zone" aria-busy={r.working("voice")}>
      <h3>Voix</h3>
      {r.working("voice") ? (
        <div className="stage-loading">
          <WaveLoading />
          <p className="small muted">
            Voix en cours de lecture par ElevenLabs <Elapsed startedAt={r.jobInfo?.startedAt} active />
          </p>
        </div>
      ) : null}
      <VoicePlayer run={r.detail.id} detail={r.detail} seekRef={r.seek} />
      {r.detail.voice ? (
        <details className="preview-details">
          <summary className="small">Juger le rythme avant de payer les images</summary>
          <PreviewPlayer
            run={r.detail.id}
            detail={r.detail}
            voiceStale={
              r.currentState?.stage === "voice" && r.currentState.status === "stale"
                ? "La voix est à refaire : l'aperçu joue l'ancienne voix."
                : null
            }
          />
        </details>
      ) : null}
    </section>
  );
}
