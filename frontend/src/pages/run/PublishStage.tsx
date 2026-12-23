import { PublishKit } from "../../components/PublishKit";
import { PublishTexts } from "../../components/PublishTexts";
import { TitlesPanel } from "../../components/TitlesPanel";
import type { RunCtx } from "./useRun";

/**
 * « Publication » (stage `publish`): the video, the cover and one column per platform (#232). No results here: they
 * live in the « Résultats » page (#231), with a link from each published platform. Does not validate: it follows
 * `state.published`.
 */
export function PublishStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!detail.final || !r.shows("publish")) return null;
  const texts = JSON.stringify([detail.title, detail.description, detail.hashtags]);
  return (
    <section className="card">
      <PublishKit
        run={detail.id}
        onChange={r.load}
        onJob={(job) => r.followJob(job)}
        busy={r.busy}
        revision={`${texts}|${r.busy}`}
      >
        <TitlesPanel
          run={detail.id}
          revision={`${texts}|${r.busy}`}
          disabled={r.busy}
          published={(detail.published ?? []).length > 0}
          onJob={(job) => r.followJob(job)}
          onSaved={() => void r.load()}
        />
        {/* Remounted once saved: the fields show what the script now holds (hashtags normalised). */}
        <PublishTexts
          key={texts}
          run={detail.id}
          title={detail.title ?? ""}
          description={detail.description ?? ""}
          hashtags={detail.hashtags ?? []}
          published={(detail.published ?? []).length > 0}
          disabled={r.busy}
          onSaved={r.onSaved}
        />
      </PublishKit>
    </section>
  );
}
