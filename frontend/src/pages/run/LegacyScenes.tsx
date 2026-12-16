import { formatUsd } from "../../format";
import { SceneCard } from "./SceneCard";
import { modelPrice, sceneWord } from "./shared";
import type { RunCtx } from "./useRun";

/** The former « Scènes » screens (cards, then the animation choice), kept behind « Ancienne vue ». */
export function LegacyScenes({ r }: { r: RunCtx }) {
  const { detail, model, chosen, scenesList, busy } = r;
  const cards = r.shows("keyframes", "clips");
  const selection = r.shows("clips");
  const play = (t: number) => r.seek.current?.(t);
  return (
    <>
      {cards ? (
        <section className="card">
          <h3>Scènes</h3>
          <div className="scenes">
            {scenesList.map((scene) => (
              <SceneCard
                key={scene.index}
                run={detail.id}
                scene={scene}
                onPlay={play}
                actions={r.sceneActions}
                animation={r.animation}
                select={
                  r.stages.length === 0 || r.current === "clips"
                    ? {
                        checked: scene.selected,
                        disabled: busy || scene.clip?.status === "pending",
                        onChange: (checked) => r.selectOne(scene.index, checked),
                      }
                    : undefined
                }
              />
            ))}
          </div>
        </section>
      ) : null}
      {selection ? (
        <section className="card selection-bar">
          <div className="actions">
            <label>
              Modèle d'animation{" "}
              <select value={model?.id ?? ""} disabled={busy || r.models.length === 0} onChange={(e) => r.setPickedModel(e.target.value)}>
                {r.models.map((m) => (
                  <option key={m.id} value={m.id} disabled={!m.key_set}>
                    {m.label} · {m.provider === "sandai" ? "Sand AI" : "WaveSpeedAI"} · {modelPrice(m)} · {m.min_duration}–{m.max_duration} s
                    {m.key_set ? "" : " · clé manquante"}
                    {m.default ? " · par défaut" : ""}
                  </option>
                ))}
              </select>
            </label>
            {model && model.key_set && !model.default ? (
              <button className="small" disabled={busy} onClick={() => void r.setDefaultModel()}>
                Utiliser ce modèle par défaut
              </button>
            ) : null}
          </div>
          {model && !model.key_set ? (
            <p className="small warn">
              Clé {model.key} manquante pour {model.label} : <a href="#/reglages">ajoutez-la dans Réglages &gt; Clés</a>. Animer est désactivé.
            </p>
          ) : null}
          <div className="actions">
            <span>
              Animées : <strong>{sceneWord(chosen.length)} sur {scenesList.length}</strong>
            </span>
            <button disabled={busy} onClick={() => void r.selectScenes(null)}>
              Toutes
            </button>
            <button disabled={busy} onClick={() => void r.selectScenes([])}>
              Aucune
            </button>
            <button disabled={busy || r.noClip.length === 0} onClick={() => void r.selectScenes(r.noClip)}>
              Seulement les scènes sans clip
            </button>
          </div>
          {r.plan ? (
            <p className="small muted">
              {sceneWord(chosen.length)} · Sélection avec {model?.label} : ≈ {formatUsd(r.plan.usd_high)} (les clips déjà faits sont gardés,
              non refaits).
            </p>
          ) : detail.clips_estimate ? (
            <p className="small muted">
              Sélection : {detail.clips_estimate.seconds} s de clip, ≈ {formatUsd(detail.clips_estimate.dollars)} (clips déjà faits compris).
            </p>
          ) : null}
          {r.currentState ? (
            <div className="actions">
              {r.canRun && chosen.length > 0 ? (
                <button className="primary" disabled={busy || !model?.key_set} onClick={() => void r.runStage("clips")}>
                  Animer {sceneWord(chosen.length)}
                  {r.plan ? ` · ~${formatUsd(r.plan.usd_high)}` : ""}
                </button>
              ) : null}
              {r.canValidate ? (
                <button className="primary" disabled={busy} onClick={() => void r.validateCurrent(false)}>
                  {chosen.length === 0 ? "Continuer sans animation et passer au montage" : "Valider et passer au montage"}
                </button>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
