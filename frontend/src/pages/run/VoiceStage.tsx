import { ReadingWarnings } from "./ReadingWarnings";
import { VoicePlayer } from "./VoicePlayer";
import type { RunCtx } from "./useRun";

/** « Voix »: the voice-over read along; the player is shared with the scene cards through `seek`. */
export function VoiceStage({ r }: { r: RunCtx }) {
  if (!r.shows("voice")) return null;
  return (
    <section className="card">
      <h3>Voix</h3>
      <VoicePlayer run={r.detail.id} detail={r.detail} seekRef={r.seek} />
      <ReadingWarnings lines={r.detail.reading_warnings ?? []} />
    </section>
  );
}
