import type { AmbienceView, ClipModelView, CostsReport, JobView, LayersSummary, SceneView } from "../../api/client";
import { drawLayers } from "../../api/engine2d";
import { setDefaultClipModel, startRunJob } from "../../api/runs";
import { generateMissingAmbience } from "../../api/scenes";
import { isDone } from "../../shared/board";
import { formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/inputs";

interface Props {
  run: string;
  scenes: SceneView[];
  busy: boolean;
  month: CostsReport | null;
  layers: LayersSummary | null;
  ambience: AmbienceView | null;
  models: ClipModelView[];
  /** The catalogue is read again (after the default model changed). */
  onModels: () => void;
  fail: (e: unknown) => void;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
  /** Saves which scenes are animated (null = every scene). */
  selectScenes: (list: number[] | null) => Promise<void>;
}

/** Above the scenes: the count, the actions on several scenes at once and the choice of the clips. */
export function BoardHeader({
  run,
  scenes,
  busy,
  month,
  layers,
  ambience,
  models,
  onModels,
  fail,
  task,
  selectScenes,
}: Props) {
  const missingImages = scenes.filter((s) => !s.image).map((s) => s.index);
  const toAnimate = scenes.filter((s) => s.selected && s.clip?.status === "missing").map((s) => s.index);
  const toDraw = layers?.scenes_to_draw ?? [];
  const model = models.find((m) => m.default);
  const pending = scenes.filter((s) => s.clip?.status === "pending");
  const missingSounds = ambience?.missing ?? [];
  const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
  return (
    <div className="board-head">
      <p className="small">
        <strong>
          {scenes.filter(isDone).length} sur {scenes.length} validées
        </strong>
        {month ? (
          <>
            {" · "}Mois en cours : <strong>{formatUsd(month.month_usd)}</strong>
          </>
        ) : null}
      </p>
      {missingImages.length > 0 || toDraw.length > 0 || toAnimate.length > 0 || missingSounds.length > 0 ? (
        <div className="actions board-group-actions" role="group" aria-label="Actions groupées">
          {missingImages.length > 0 ? (
            <span className="small">
              {missingImages.length} {plural(missingImages.length, "image manquante", "images manquantes")} ·{" "}
              <Button
                disabled={busy}
                onClick={() =>
                  task("Dessiner les images manquantes", (confirmed) =>
                    startRunJob(run, { action: "regenerate", step: "visuals", scenes: missingImages, confirmed }),
                  )
                }
              >
                Dessiner les images manquantes
              </Button>
            </span>
          ) : null}
          {missingSounds.length > 0 ? (
            <span className="small">
              <Button
                disabled={busy}
                onClick={() =>
                  task("Générer les bruitages manquants", (confirmed) =>
                    generateMissingAmbience(run, { confirmed }),
                  )
                }
              >
                Générer les bruitages manquants ({missingSounds.length}, ≈ {formatUsd(ambience?.missing_usd ?? 0)})
              </Button>
            </span>
          ) : null}
          {toDraw.length > 0 ? (
            <span className="small">
              {toDraw.length} {plural(toDraw.length, "scène sans calques", "scènes sans calques")}
              {layers && layers.usd_high > 0 ? ` · ≈ ${formatUsd(layers.usd_high)}` : ""} ·{" "}
              <Button
                disabled={busy}
                title="Dessine les calques manquants des scènes en moteur 2D, les compose, puis lance leur aperçu (une confirmation avant tout paiement)."
                onClick={() =>
                  task("Lancer l'animation 2D des scènes", (confirmed) =>
                    drawLayers(run, { scenes: null, then_preview: true, confirmed }),
                  )
                }
              >
                Lancer l'animation 2D des {toDraw.length} {plural(toDraw.length, "scène", "scènes")}
              </Button>
            </span>
          ) : null}
          {toAnimate.length > 0 ? (
            <span className="small">
              {toAnimate.length} {plural(toAnimate.length, "scène à animer", "scènes à animer")}
              {model && !model.key_set ? " · clé du modèle manquante" : ""} ·{" "}
              <Button
                disabled={busy || !model?.key_set}
                onClick={() =>
                  task("Générer les clips IA des scènes cochées", (confirmed) =>
                    startRunJob(run, { action: "animate", model: model?.id, confirmed }),
                  )
                }
              >
                Générer les clips IA ({toAnimate.length})
              </Button>
            </span>
          ) : null}
        </div>
      ) : null}
      <div className="actions">
        <label className="small">
          Modèle d'animation par défaut{" "}
          <Select
            value={model?.id ?? ""}
            disabled={busy || models.length === 0}
            onChange={(e) =>
              void setDefaultClipModel(e.target.value).then(onModels, fail)
            }
          >
            {models.map((m) => (
              <option key={m.id} value={m.id} disabled={!m.key_set}>
                {m.label}
                {m.key_set ? "" : " · clé manquante"}
              </option>
            ))}
          </Select>
        </label>
        <span className="small" id="animate-choice">
          Clips IA :
        </span>
        <span role="group" aria-labelledby="animate-choice" className="actions">
          <Button size="small" disabled={busy} onClick={() => selectScenes(null)}>
            Toutes
          </Button>
          <Button size="small" disabled={busy} onClick={() => selectScenes([])}>
            Aucune
          </Button>
          <Button size="small"
            disabled={busy || scenes.every((s) => s.clip?.status !== "missing")}
            onClick={() => selectScenes(scenes.filter((s) => s.clip?.status === "missing").map((s) => s.index))}
          >
            Seulement les scènes sans clip
          </Button>
        </span>
        {pending.length ? (
          <Button size="small"
            disabled={busy || !model?.key_set}
            title="Reprend la tâche déjà lancée chez le fournisseur : rien n'est payé deux fois."
            onClick={() =>
              task("Reprendre les clips en attente", (confirmed) =>
                startRunJob(run, { action: "animate", model: model?.id, confirmed }),
              )
            }
          >
            Reprendre les clips en attente ({pending.length})
          </Button>
        ) : null}
      </div>
    </div>
  );
}
