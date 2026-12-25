import { TextsEditor } from "../../shared/Editors";
import { ProofreadingPanel } from "./ProofreadingPanel";
import { RewritePanel } from "./RewritePanel";
import { ScriptReader } from "./ScriptReader";
import { SceneStructure } from "./SceneStructure";
import { Elapsed, PhaseList, Skeleton } from "../../shared/Loading";
import type { RunCtx } from "../../shared/useRun";
import { Panel } from "../../ui/Panel";

/** « Script »: the reading, or the « Textes » editor in its place (its open state lives in `useRun`). */
export function ScriptStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.shows("script")) return null;
  return (
    <Panel title="Script" level={3} className="loading-zone" aria-busy={r.working("script")}>
      {r.working("script") ? (
        <div className="stage-loading">
          <PhaseList
            phases={[
              { id: "writing", label: "Écriture" },
              { id: "style", label: "Travail du style" },
              { id: "review", label: "Relecture comme un spectateur" },
            ]}
            current={r.jobInfo?.phase}
          />
          <Skeleton lines={5} />
          <p className="small muted">
            Écriture en cours <Elapsed startedAt={r.jobInfo?.startedAt} active />. Vous pouvez quitter cette page, l'écriture continue.
            Gardez l'application ouverte.
          </p>
        </div>
      ) : null}
      {r.editingTexts ? (
        <TextsEditor
          run={detail.id}
          value={{ scenes: r.scenesList }}
          disabled={r.busy}
          beforeSave={r.guardEdit("script")}
          onCancel={() => r.setEditingTexts(false)}
          onSaved={(result) => {
            r.setEditingTexts(false);
            r.onSaved(result);
          }}
        />
      ) : (
        <>
        <ScriptReader
          detail={detail}
          busy={r.busy}
          onEdit={() => r.setEditingTexts(true)}
          reviewOpen={r.opened.review}
          onToggleReview={(open) => r.setOpen("review", open)}
          onRewriteDuration={(range) => r.rewriteForDuration(range)}
          reviewing={r.working("review")}
          beforeSave={r.guardEdit("script")}
          onSaved={r.onSaved}
        />
        <SceneStructure
          detail={detail}
          busy={r.busy}
          proposal={r.planProposal}
          onPlan={(scene) => r.proposePlan(scene)}
          onChanged={() => {
            r.setPlanProposal(null);
            void r.load();
          }}
          beforeSave={r.guardEdit("script")}
        />
        <RewritePanel
          detail={detail}
          busy={r.busy}
          instructions={r.instructions}
          onInstructions={r.setInstructions}
          onRewrite={(includePoints) => r.rewriteScript(includePoints)}
          rewriting={r.working("rewrite")}
          beforeSave={r.guardEdit("script")}
          onSaved={r.onSaved}
        />
        <ProofreadingPanel
          detail={detail}
          busy={r.busy}
          onRead={() => r.proofreadScript()}
          checking={r.working("proofread")}
          open={r.opened.proofreading}
          onToggle={(open) => r.setOpen("proofreading", open)}
          beforeSave={r.guardEdit("script")}
          onSaved={r.onSaved}
        />
        </>
      )}
    </Panel>
  );
}
