import { TextsEditor } from "../../components/Editors";
import { ProofreadingPanel } from "../../components/ProofreadingPanel";
import { RewritePanel } from "../../components/RewritePanel";
import { ScriptReader } from "../../components/ScriptReader";
import { SceneStructure } from "../../components/SceneStructure";
import { Elapsed, PhaseList, Skeleton } from "../../components/Loading";
import type { RunCtx } from "./useRun";

/** « Script »: the reading, or the « Textes » editor in its place (its open state lives in `useRun`). */
export function ScriptStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.shows("script")) return null;
  return (
    <section className="card loading-zone" aria-busy={r.working("script")}>
      <h3>Script</h3>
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
          value={{
            title: detail.title ?? "",
            description: detail.description ?? "",
            hashtags: detail.hashtags ?? [],
            setting: detail.setting ?? "",
            palette: detail.palette ?? "warm",
            emotion: detail.emotion ?? "",
            scenes: r.scenesList,
          }}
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
          onRewriteDuration={(range) => void r.rewriteForDuration(range)}
        />
        <SceneStructure
          detail={detail}
          busy={r.busy}
          proposal={r.planProposal}
          onPlan={(scene) => void r.proposePlan(scene)}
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
          onRewrite={(includePoints) => void r.rewriteScript(includePoints)}
          beforeSave={r.guardEdit("script")}
          onSaved={r.onSaved}
        />
        <ProofreadingPanel
          detail={detail}
          busy={r.busy}
          onRead={() => void r.proofreadScript()}
          beforeSave={r.guardEdit("script")}
          onSaved={r.onSaved}
        />
        </>
      )}
    </section>
  );
}
