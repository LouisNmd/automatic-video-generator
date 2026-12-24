import { HookPanel } from "../../components/HookPanel";
import { Elapsed } from "../../components/Loading";
import type { RunCtx } from "./useRun";
import { Panel } from "../../ui/Panel";

/** « Accroche » (stage `hook`): shown unless the stage does not apply to this video. */
export function HookStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.stages.some((s) => s.stage === "hook" && s.status !== "skipped") || !r.shows("hook")) return null;
  return (
    <Panel title="Accroche" level={3} className="loading-zone" aria-busy={r.working("hook")}>
      {r.working("hook") ? (
        <div className="stage-loading">
          <div className="hook-skeletons" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card skeleton-card">
                <span className="skeleton-line" style={{ width: "80%" }} />
                <span className="skeleton-line" style={{ width: "55%" }} />
              </div>
            ))}
          </div>
          <p className="small muted">
            Recherche d'accroches en cours <Elapsed startedAt={r.jobInfo?.startedAt} active />
          </p>
        </div>
      ) : null}
      <HookPanel
        run={detail.id}
        busy={r.busy}
        version={detail.version}
        beforeSave={r.guardEdit("hook")}
        changed={(job) => {
          if (job) r.followJob(job);
          r.load();
        }}
        search={() => r.runStage("hook")}
        searching={r.working("hook")}
        keep={() => r.validateCurrent(true)}
      />
    </Panel>
  );
}
