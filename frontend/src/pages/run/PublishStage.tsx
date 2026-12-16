import { PublishKit } from "../../components/PublishKit";
import type { RunCtx } from "./useRun";

/**
 * « Publication » (stage `publish`): the video, the cover and one column per platform (#232). No results here: they
 * live in the « Résultats » page (#231), with a link from each published platform. Does not validate: it follows
 * `state.published`.
 */
export function PublishStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!detail.final || !r.shows("publish")) return null;
  return (
    <section className="card">
      <PublishKit run={detail.id} onChange={r.load} />
    </section>
  );
}
