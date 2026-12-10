import type { RunDetail } from "../api/client";
import { BEAT_LABELS, CAMERA_LABELS } from "../labels";
import { spokenText, spokenWords } from "./Editors";

/**
 * The whole script, readable without a click: the text the voice reads, the story beats, the cast, the claims
 * to be checked and, folded, the shot of each scene. The warnings are the engine's (``script_check``): the
 * front counts words with the editor's rule and invents no rule of its own.
 */
export function ScriptReader({
  detail,
  busy,
  onEdit,
}: {
  detail: RunDetail;
  busy: boolean;
  onEdit: () => void;
}) {
  const scenes = detail.scenes ?? [];
  const cast = detail.cast ?? [];
  const names = new Map(cast.map((c) => [c.id, c.name || c.id]));
  const counts = scenes.map((scene) => spokenWords(scene.text).length);
  const total = counts.reduce((sum, n) => sum + n, 0);
  const check = detail.script_check;
  const [low, high] = detail.target_duration ?? [];
  const target = low !== undefined && high !== undefined ? `cible ${low}-${high} s` : null;
  const overLimit = (index: number) =>
    counts[index] > (index === 0 ? detail.max_hook_words || Infinity : detail.max_scene_words || Infinity);

  return (
    <div className="script-reader">
      <div className="script-head">
        <div>
          <p>
            <strong>{detail.title || "Sans titre"}</strong>
          </p>
          <p className="small muted">
            {check?.valid && check.duration != null ? `~${Math.round(check.duration)} s` : "durée inconnue"} · {total} mots
            {target ? ` (${target})` : ""}
          </p>
        </div>
        <div>
          <button className="primary" disabled={busy} onClick={onEdit}>
            Modifier le script
          </button>
          {busy ? <p className="small muted">Une tâche est en cours sur cette vidéo.</p> : null}
        </div>
      </div>

      {check && !check.valid ? <p className="error small">{check.error}</p> : null}
      {check?.valid && (check.problems ?? []).length ? (
        <ul className="warn small" aria-label="Avertissements sur le script">
          {(check.problems ?? []).map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      {cast.length ? (
        <>
          <h4>Personnages</h4>
          <ul className="script-cast">
            {cast.map((member) => (
              <li key={member.id}>
                <strong>{member.name || member.id}</strong>
                {member.real_person ? <span className="pill">personne réelle</span> : null}
                <span className="small muted"> {member.look}</span>
              </li>
            ))}
          </ul>
        </>
      ) : null}

      <h4>Scènes</h4>
      <ol className="script-scenes">
        {scenes.map((scene, i) => (
          <li key={scene.index} className="script-scene" aria-label={`Scène ${scene.index} du script`}>
            <p className="small">
              <strong>Scène {scene.index}</strong>
              {scene.beat ? <span className="pill">{BEAT_LABELS[scene.beat] ?? scene.beat}</span> : null}
              <span className={overLimit(i) ? "error" : "muted"}>
                {" "}
                {counts[i]} mots{overLimit(i) ? " : trop long" : ""}
              </span>
            </p>
            <p className="spoken">{spokenText(scene.text)}</p>
            {(scene.shot?.characters ?? []).length ? (
              <p className="small muted">
                Avec : {(scene.shot?.characters ?? []).map((id) => names.get(id) ?? id).join(", ")}
              </p>
            ) : null}
            {(scene.claims ?? []).length ? (
              <ul className="small claims" aria-label="Affirmations à vérifier">
                {(scene.claims ?? []).map((claim) => (
                  <li key={claim}>{claim}</li>
                ))}
              </ul>
            ) : null}
            {scene.shot ? (
              <details className="shot-plan">
                <summary className="small">Plan</summary>
                <dl className="shot">
                  <dt>Image de départ</dt>
                  <dd>
                    {scene.shot.frame}
                    {scene.image_prompt ? <span className="pill">prompt modifié à la main</span> : null}
                  </dd>
                  <dt>Animation</dt>
                  <dd>
                    {scene.shot.motion || "non écrite"}
                    {scene.motion_prompt ? <span className="pill">prompt modifié à la main</span> : null}
                  </dd>
                  <dt>Caméra</dt>
                  <dd>{CAMERA_LABELS[scene.shot.camera ?? ""] ?? scene.shot.camera}</dd>
                  <dt>Lumière</dt>
                  <dd>{scene.shot.light}</dd>
                </dl>
              </details>
            ) : null}
          </li>
        ))}
      </ol>

      <h4>Publication</h4>
      <p className="small">{detail.description}</p>
      <p className="small muted">{(detail.hashtags ?? []).map((h) => `#${h}`).join(" ")}</p>
      {detail.brief ? (
        <p className="small muted brief">
          Angle demandé : <span className="brief-text">{detail.brief}</span>
        </p>
      ) : null}
      <p className="small muted">
        Ambiance : {detail.setting ?? "non renseignée"} · palette {detail.palette === "cold" ? "froide" : "chaude"}
      </p>
    </div>
  );
}
