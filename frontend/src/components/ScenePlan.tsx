import { useEffect, useState } from "react";
import { api, type ScenePrompt, type SceneView } from "../api/client";
import { CopyButton } from "./PublishKit";

/**
 * What the key frame of a scene is made of (#293): the common style, the description of this image, and the
 * whole prompt sent to Gemini. The server composes the text; nothing is put together here.
 */
export function ImagePlan({
  base,
  scene,
  busy,
  version,
  onSave,
}: {
  base: string;
  scene: SceneView;
  busy: boolean;
  version: string | undefined;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
}) {
  const number = scene.index + 1;
  const frame = scene.shot?.frame ?? "";
  const [draft, setDraft] = useState<string | null>(null);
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
      <label className="small">
        Description de cette image
        <textarea
          rows={3}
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
      </label>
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
