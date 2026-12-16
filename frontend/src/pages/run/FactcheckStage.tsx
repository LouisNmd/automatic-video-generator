import { FactcheckPanel } from "../../components/FactcheckPanel";
import type { RunCtx } from "./useRun";

/** « Vérification » (stage `factcheck`): the verdicts and the small editor of a contested scene. */
export function FactcheckStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  const check = detail.factcheck;
  if (!check || !r.shows("factcheck")) return null;
  return (
    <section className="card">
      <h3>
        Vérification des faits{" "}
        {check.false_count ? <span className="pill pill-error">{check.false_count} fausse(s)</span> : null}
        {check.doubtful_count ? <span className="pill pill-busy">{check.doubtful_count} douteuse(s)</span> : null}
      </h3>
      {check.accepted_by_user && check.false_count ? (
        <p className="small warn">Affirmations fausses maintenues par vous (--accept-factcheck).</p>
      ) : null}
      {check.outdated ? <p className="small muted">Le script a changé depuis : la vérification sera refaite au prochain « Reprendre ».</p> : null}
      <FactcheckPanel
        run={detail.id}
        detail={detail}
        busy={r.busy}
        beforeSave={r.guardEdit("factcheck")}
        saved={r.onFactcheckFixed}
        recheck={() => void r.runStage("factcheck")}
      />
    </section>
  );
}
