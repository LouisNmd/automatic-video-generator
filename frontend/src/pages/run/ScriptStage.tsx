import { TextsEditor } from "../../components/Editors";
import { ScriptReader } from "../../components/ScriptReader";
import { modelPrice } from "./shared";
import type { RunCtx } from "./useRun";

/** « Script »: the reading, or the « Textes » editor in its place (its open state lives in `useRun`). */
export function ScriptStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.shows("script")) return null;
  return (
    <section className="card">
      <h3>Script</h3>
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
          castIds={(detail.cast ?? []).map((c) => c.id)}
          clipPrice={r.model ? modelPrice(r.model) : undefined}
          onRewrite={(scene, hint) => void r.rewriteMotion(scene, hint)}
          proposal={r.proposal}
          disabled={r.busy}
          beforeSave={r.guardEdit("script")}
          onCancel={() => r.setEditingTexts(false)}
          onSaved={(result) => {
            r.setEditingTexts(false);
            r.onSaved(result);
          }}
        />
      ) : (
        <ScriptReader
          detail={detail}
          busy={r.busy}
          onEdit={() => r.setEditingTexts(true)}
          onReview={() => void r.reviewScript()}
          onRewriteDuration={(range) => void r.rewriteForDuration(range)}
        />
      )}
    </section>
  );
}
