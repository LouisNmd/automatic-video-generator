import { mediaUrl, type SceneView } from "../../api/client";
import { ImageDrop } from "../../components/Editors";
import { sceneNumber } from "../../format";
import { BEAT_LABELS, CAMERA_LABELS } from "../../labels";
import { clock } from "../../timeline";
import { CLIP_STATUS, IMAGE_KINDS, type Animation, type SceneActions, type SceneSelect } from "./shared";

export function SceneCard({
  run,
  scene,
  onPlay,
  actions,
  select,
  animation,
}: {
  run: string;
  scene: SceneView;
  onPlay: (t: number) => void;
  actions?: SceneActions;
  select?: SceneSelect;
  animation?: Animation;
}) {
  const clip = scene.clip;
  const image = (
    <>
      {scene.image ? <img src={mediaUrl(run, scene.image)} alt={`Image clé de la scène ${scene.index}`} /> : <span className="thumb-empty">Image manquante</span>}
      <span className={`badge badge-${scene.image_kind}`}>{IMAGE_KINDS[scene.image_kind ?? "missing"]}</span>
    </>
  );
  return (
    <article className="scene" aria-label={`Scène ${scene.index}`}>
      <div className="scene-media">
        {actions ? (
          <ImageDrop
            url={`/api/runs/${encodeURIComponent(run)}/images/scene/${scene.index}`}
            disabled={actions.busy}
            onDone={actions.reload}
            beforeSave={actions.guard}
          >
            {image}
          </ImageDrop>
        ) : (
          image
        )}
      </div>
      <div className="scene-body">
        <header>
          <strong>Scène {sceneNumber(scene.index)}</strong>
          {select ? (
            <label className="scene-select small">
              <input
                type="checkbox"
                checked={select.checked}
                disabled={select.disabled}
                onChange={(e) => select.onChange(e.target.checked)}
              />
              Animer cette scène
              {scene.clip?.status === "pending" ? <span className="muted"> (en cours chez le fournisseur)</span> : null}
              {select.checked ? null : <span className="muted"> (image fixe)</span>}
            </label>
          ) : null}
          {scene.beat ? <span className="pill">{BEAT_LABELS[scene.beat] ?? scene.beat}</span> : null}
          {scene.start !== null && scene.start !== undefined ? (
            <button className="link" onClick={() => onPlay(scene.start ?? 0)}>
              ▶ {clock(scene.start)} ({(scene.duration ?? 0).toFixed(1)} s)
            </button>
          ) : null}
        </header>
        <p className="scene-text">{scene.text}</p>
        {scene.shot ? (
          <dl className="shot">
            <dt>Image de départ</dt>
            <dd>{scene.shot.frame}</dd>
            <dt>Animation</dt>
            <dd>{scene.shot.motion || "non écrite : ancien prompt à petits mouvements"}</dd>
            <dt>Caméra</dt>
            <dd>{CAMERA_LABELS[scene.shot.camera ?? ""] ?? scene.shot.camera}</dd>
            <dt>Lumière</dt>
            <dd>{scene.shot.light}</dd>
            <dt>Personnages</dt>
            <dd>{(scene.shot.characters ?? []).join(", ") || "aucun"}</dd>
          </dl>
        ) : (
          <p className="muted small">Pas de plan (script d'avant le format dessin animé).</p>
        )}
        {scene.prompt ? (
          <details>
            <summary className="small">Prompt envoyé</summary>
            <pre className="prompt">{scene.prompt}</pre>
          </details>
        ) : null}
        <p className="small">
          <span className={`pill clip-${clip?.status}`}>{CLIP_STATUS[clip?.status ?? "missing"]}</span>
          {clip?.duration ? ` ${clip.duration.toFixed(1)} s` : ""}
          {clip?.task_id && clip.status === "pending" ? <span className="muted"> tâche {clip.task_id}</span> : null}
          {clip?.model ? <span className="muted"> · fait avec {animation?.label(clip.model) ?? clip.model}</span> : null}
        </p>
        {clip?.warning ? (
          <p className="small" role="status">
            <span className="warn">{clip.warning}</span>
          </p>
        ) : null}
        {clip?.media ? <video className="clip" src={mediaUrl(run, clip.media)} controls muted preload="none" /> : null}
        {clip?.media && clip.model && animation?.model && clip.model !== animation.model.id && actions ? (
          <p className="small">
            <span className="warn">déjà animée avec {animation.label(clip.model)}, conservée</span>{" "}
            <button
              className="small"
              disabled={actions.busy || !animation.model.key_set}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "clips", scenes: [scene.index], model: animation.model?.id },
                  `Refaire le clip de la scène ${scene.index} avec ${animation.model?.label}`,
                  "Un nouveau clip est payé, l'ancien reste sur le disque.",
                )
              }
            >
              Refaire avec {animation.model.label}
            </button>
          </p>
        ) : null}
        {actions ? (
          <div className="actions scene-actions">
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run({ action: "regenerate", step: "visuals", scenes: [scene.index] }, `Redessiner l'image de la scène ${scene.index}`)
              }
            >
              Refaire l'image
            </button>
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "clips", scenes: [scene.index], model: animation?.model?.id },
                  `Refaire le clip de la scène ${scene.index}`,
                )
              }
            >
              Refaire le clip
            </button>
            <button disabled={actions.busy} onClick={() => actions.editTexts(scene.index)}>
              Modifier les textes de cette scène
            </button>
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "voice", scenes: [scene.index] },
                  "Refaire la voix",
                  "La voix est lue d'une seule prise : c'est toute la voix qui sera refaite, pas seulement cette scène.",
                )
              }
            >
              Refaire la voix
            </button>
          </div>
        ) : null}
      </div>
    </article>
  );
}
