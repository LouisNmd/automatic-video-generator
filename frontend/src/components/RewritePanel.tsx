import { useState } from "react";
import { api, json, type RunDetail, type ScriptSaved } from "../api/client";

/** « Réécrire les points signalés » (#299): a paid proposal, accepted scene by scene. */
export function RewritePanel({
  detail,
  busy,
  onRewrite,
  beforeSave,
  onSaved,
}: {
  detail: RunDetail;
  busy: boolean;
  onRewrite: () => void;
  beforeSave: () => Promise<boolean>;
  onSaved: (result: ScriptSaved) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const review = detail.review;
  const found = review && !review.outdated ? (review.issues ?? []).length + (review.missed ?? []).length : 0;
  const proposal = detail.rewrite;
  const scenes = proposal?.scenes ?? [];
  if (!found && !scenes.length) return null;

  const accept = async (scene: NonNullable<typeof scenes>[number]) => {
    setError(null);
    if (!(await beforeSave())) return;
    const patch = { scenes: [{ index: scene.index, text: scene.after, claims: scene.claims ?? [] }], cast: [] };
    try {
      onSaved(await api<ScriptSaved>(`/api/runs/${encodeURIComponent(detail.id)}/script`, json("PUT", patch)));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section className="rewrite" aria-label="Réécriture des points signalés">
      {found ? (
        <>
          <p className="small">
            La relecture a trouvé {found} point{found > 1 ? "s" : ""}. Vous pouvez les corriger vous-même ou demander une réécriture.
          </p>
          <button type="button" disabled={busy} onClick={onRewrite}>
            Réécrire les points signalés
          </button>
        </>
      ) : null}
      {proposal?.refused ? <p className="warn small">Proposition refusée : {proposal.refused}.</p> : null}
      {scenes.length && detail.factcheck ? (
        <p className="small warn">Accepter une scène rend son fact-check à refaire.</p>
      ) : null}
      {scenes.map((scene) => (
        <div key={scene.index} className="card">
          <p className="small muted">Scène {scene.index + 1}, avant : {scene.before}</p>
          <p className="small">Après : {scene.after}</p>
          <button type="button" disabled={busy} onClick={() => void accept(scene)}>
            Accepter la scène {scene.index + 1}
          </button>
        </div>
      ))}
      {error ? <p className="error small">{error}</p> : null}
    </section>
  );
}
