import { useEffect, useState } from "react";
import { api, type CastView, type ScenePrompt, type SceneView } from "../api/client";
import { CopyButton } from "./PublishKit";
import { Field } from "./Field";
import { TextArea } from "./TextArea";

/** The framings a shot may have (the labels of the assembly moves are not among them). */
const SHOT_CAMERAS: Record<string, string> = {
  static: "plan fixe",
  slow_push_in: "lente avancée",
  slow_pull_out: "lent recul",
  slow_pan: "lent panoramique",
  crash_zoom: "zoom brusque (révélation)",
};

/**
 * What the key frame of a scene is made of (#293): the common style, the description of this image, and the
 * whole prompt sent to Gemini. The server composes the text; nothing is put together here.
 */
export function ImagePlan({
  base,
  scene,
  busy,
  version,
  cast,
  onSave,
}: {
  cast: CastView[];
  base: string;
  scene: SceneView;
  busy: boolean;
  version: string | undefined;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
}) {
  const number = scene.index + 1;
  const frame = scene.shot?.frame ?? "";
  const [draft, setDraft] = useState<string | null>(null);
  const light = scene.shot?.light ?? "";
  const [lightDraft, setLightDraft] = useState<string | null>(null);
  const camera = scene.shot?.camera ?? "static";
  const characters = scene.shot?.characters ?? [];
  const [sent, setSent] = useState<ScenePrompt | null>(null);

  useEffect(() => {
    let current = true;
    api<ScenePrompt>(`${base}/scenes/${scene.index}/prompt`).then(
      (p) => current && setSent(p),
      () => current && setSent(null),
    );
    return () => {
      current = false;
    };
  }, [base, scene.index, version]);

  return (
    <div className="image-plan">
      <section aria-label={`Style commun de la scène ${number}`}>
        <p className="small">
          <strong>Style commun (toutes les images)</strong> <a href="#/reglages">Modifier dans les réglages</a>
        </p>
        <p className="small muted prompt-text">{sent?.common ?? "–"}</p>
      </section>
      <Field label="Description de cette image">
        <TextArea
          aria-label={`Description de l'image de la scène ${number}`}
          value={draft ?? frame}
          disabled={busy}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => {
            if (draft === null) return;
            if (draft === frame) setDraft(null);
            else void onSave({ shot: { frame: draft } }).then(() => setDraft(null));
          }}
        />
      </Field>
      <p className="small">
        <label>
          Cadrage et caméra{" "}
          <select
            aria-label={`Cadrage de la scène ${number}`}
            value={camera}
            disabled={busy}
            onChange={(e) => void onSave({ shot: { camera: e.target.value } })}
          >
            {Object.entries(SHOT_CAMERAS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </label>{" "}
        <label>
          Lumière{" "}
          <input
            aria-label={`Lumière de la scène ${number}`}
            value={lightDraft ?? light}
            disabled={busy}
            onChange={(e) => setLightDraft(e.target.value)}
            onBlur={() => {
              if (lightDraft === null) return;
              if (lightDraft === light) setLightDraft(null);
              else void onSave({ shot: { light: lightDraft } }).then(() => setLightDraft(null));
            }}
          />
        </label>
      </p>
      {cast.length ? (
        <p className="small" role="group" aria-label={`Personnages présents dans la scène ${number}`}>
          Personnages présents :{" "}
          {cast.map((member) => (
            <label key={member.id}>
              <input
                type="checkbox"
                checked={characters.includes(member.id)}
                disabled={busy}
                onChange={(e) =>
                  void onSave({
                    shot: {
                      characters: e.target.checked
                        ? [...characters, member.id]
                        : characters.filter((id) => id !== member.id),
                    },
                  })
                }
              />{" "}
              {member.name || member.id}{" "}
            </label>
          ))}
        </p>
      ) : null}
      <p className="small muted">Modifier l'image redessine l'image clé (payant) et refait son clip à l'animation.</p>
      {scene.image_prompt ? (
        <p className="small warn">
          Le prompt de cette image est écrit à la main : il remplace cette description. Le style commun reste ajouté.
        </p>
      ) : null}
      <section aria-label={`Prompt envoyé à Gemini pour la scène ${number}`}>
        <p className="small">
          <strong>Prompt envoyé à Gemini</strong> {sent ? <CopyButton text={sent.prompt} /> : null}
        </p>
        {sent?.note ? <p className="small muted">{sent.note}</p> : null}
        <p className="small muted prompt-text">{sent?.prompt ?? "Indisponible"}</p>
      </section>
    </div>
  );
}

/** Proposals of Claude already put in a draft: a remounted panel must not apply one again over a later text. */
const applied = new Set<number>();

/** What happens during the scene, for a scene animated by an AI clip (#291). */
export function MotionPlan({
  scene,
  busy,
  draft,
  setDraft,
  proposal,
  onRewrite,
  onSave,
}: {
  scene: SceneView;
  busy: boolean;
  /** The text typed and not yet saved (kept by the panel across scene changes). */
  draft: string;
  setDraft: (value: string) => void;
  proposal?: { scene: number; motion: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
}) {
  const number = scene.index + 1;
  const saved = scene.shot?.motion ?? "";
  const [hint, setHint] = useState("");

  useEffect(() => {
    if (!proposal || proposal.scene !== scene.index || applied.has(proposal.seq)) return;
    applied.add(proposal.seq);
    setDraft(proposal.motion);
  }, [proposal, scene.index, setDraft]);

  return (
    <div className="image-plan">
      <Field label="Ce qui se passe pendant la scène, de l'image de départ à la pose finale" hint="En anglais">
        <TextArea
          aria-label={`Animation de la scène ${number}`}
          value={draft}
          disabled={busy}
          onChange={(e) => setDraft(e.target.value)}
        />
      </Field>
      {draft !== saved ? (
        <p className="small">
          <button type="button" className="small primary" disabled={busy} onClick={() => void onSave({ shot: { motion: draft } })}>
            Enregistrer l'animation
          </button>{" "}
          <button type="button" className="small" onClick={() => setDraft(saved)}>
            Annuler
          </button>
        </p>
      ) : null}
      {draft.trim() ? null : (
        <p className="small muted">Pas de mouvement écrit : le clip garde l'ancien prompt à petits mouvements.</p>
      )}
      {onRewrite ? (
        <p className="small">
          <label>
            Consigne pour Claude (facultatif){" "}
            <input type="text" maxLength={300} value={hint} onChange={(e) => setHint(e.target.value)} />
          </label>{" "}
          <button type="button" className="small" disabled={busy} onClick={() => onRewrite(scene.index, hint)}>
            {saved.trim() ? "Réécrire l'animation avec Claude" : "Écrire l'animation avec Claude"}
          </button>
        </p>
      ) : null}
    </div>
  );
}
