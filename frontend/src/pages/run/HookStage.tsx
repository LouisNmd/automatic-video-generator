import { HookPanel } from "../../components/HookPanel";
import type { RunCtx } from "./useRun";

/** « Accroche » (stage `hook`): shown unless the stage does not apply to this video. */
export function HookStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.stages.some((s) => s.stage === "hook" && s.status !== "skipped") || !r.shows("hook")) return null;
  return (
    <section className="card">
      <h3>Accroche</h3>
      <HookPanel
        run={detail.id}
        busy={r.busy}
        version={detail.version}
        beforeSave={r.guardEdit("hook")}
        changed={(job) => {
          if (job) r.followJob(job);
          r.load();
        }}
        search={() => void r.runStage("hook")}
        keep={() => void r.validateCurrent(true)}
      />
    </section>
  );
}
