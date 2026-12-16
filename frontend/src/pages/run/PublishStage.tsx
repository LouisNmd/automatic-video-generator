import { mediaUrl } from "../../api/client";
import { PublishKit } from "../../components/PublishKit";
import { ResultsBlock } from "../../components/ResultsBlock";
import type { RunCtx } from "./useRun";

/** « Vidéo finale »: the video, the publication kit and the results, for the assembly and publication stages. */
export function PublishStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!detail.final || !r.shows("assemble", "publish")) return null;
  return (
    <section className="card">
      <h3>Vidéo finale</h3>
      <video className="final" src={mediaUrl(detail.id, detail.final)} controls preload="metadata" />
      <PublishKit run={detail.id} onChange={r.load} />
      <ResultsBlock run={detail.id} />
    </section>
  );
}
