import { Elapsed, WaveLoading } from "../../shared/Loading";
import { PreviewPlayer } from "../../shared/PreviewPlayer";
import { VoicePlayer } from "./VoicePlayer";
import { DeliveryRecall } from "../../shared/Delivery";
import type { RunCtx } from "../../shared/useRun";
import { Disclosure } from "../../ui/Disclosure";
import { Panel } from "../../ui/Panel";

/** « Voix »: the voice-over read along; the player is shared with the scene cards through `seek`. */
export function VoiceStage({ r }: { r: RunCtx }) {
  if (!r.shows("voice")) return null;
  return (
    <Panel title="Voix" level={3} className="loading-zone" aria-busy={r.working("voice")}>
      {r.working("voice") ? (
        <div className="stage-loading">
          <WaveLoading />
          <p className="small muted">
            Voix en cours de lecture par ElevenLabs <Elapsed startedAt={r.jobInfo?.startedAt} active />
          </p>
        </div>
      ) : null}
      <DeliveryRecall detail={r.detail} />
      <VoicePlayer run={r.detail.id} detail={r.detail} seekRef={r.seek} />
      {r.detail.voice ? (
        <Disclosure className="preview-details" title="Juger le rythme avant de payer les images" summaryProps={{ "className": "small" }}>
          <PreviewPlayer
            run={r.detail.id}
            detail={r.detail}
            voiceStale={
              r.currentState?.stage === "voice" && r.currentState.status === "stale"
                ? "La voix est à refaire : l'aperçu joue l'ancienne voix."
                : null
            }
          />
        </Disclosure>
      ) : null}
    </Panel>
  );
}
