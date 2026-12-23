import { FactcheckPanel } from "../../components/FactcheckPanel";
import { Elapsed, PhaseList, Skeleton } from "../../components/Loading";
import type { RunCtx } from "./useRun";
import { Badge } from "../../ui/Badge";

/** « Vérification » (stage `factcheck`): the verdicts and the small editor of a contested scene. */
export function FactcheckStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  const check = detail.factcheck;
  const working = r.working("factcheck");
  if ((!check && !working) || !r.shows("factcheck")) return null;
  return (
    <section className="card loading-zone" aria-busy={working}>
      {working ? (
        <div className="stage-loading">
          <h3>Vérification des faits</h3>
          <PhaseList
            phases={[
              { id: "search", label: "Recherche des sources" },
              { id: "report", label: "Verdicts" },
            ]}
            current={r.jobInfo?.phase}
          />
          <Skeleton lines={4} />
          <p className="small muted">
            Vérification en cours <Elapsed startedAt={r.jobInfo?.startedAt} active />
          </p>
        </div>
      ) : null}
      {check ? (
        <>
      <h3>
        Vérification des faits{" "}
        {check.false_count ? <Badge tone="error">{check.false_count} {check.false_count === 1 ? "fausse" : "fausses"}</Badge> : null}
        {check.doubtful_count ? <Badge tone="attention">{check.doubtful_count} douteuse(s)</Badge> : null}
      </h3>
      {check.accepted_by_user && check.false_count ? (
        <p className="small warn">Affirmations fausses que vous avez choisi de maintenir.</p>
      ) : null}
      {check.outdated ? <p className="small muted">Le script a changé depuis : la vérification est à refaire (« Relancer »).</p> : null}
      <FactcheckPanel
        run={detail.id}
        detail={detail}
        busy={r.busy}
        beforeSave={r.guardEdit("factcheck")}
        saved={r.onFactcheckFixed}
        recheck={() => void r.runStage("factcheck")}
      />
        </>
      ) : null}
    </section>
  );
}
