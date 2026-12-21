import { useState } from "react";
import type { RunDetail } from "../api/client";
import { sceneNumber } from "../format";
import { BEAT_LABELS, CAMERA_LABELS } from "../labels";
import { spokenText, spokenWords } from "./Editors";

/** The text of a scene with its key word picked out (case and accents do not matter: the same rule as the edit). */
function highlighted(text: string, emphasis: string | null | undefined) {
  const key = (emphasis ?? "").trim();
  if (!key) return text;
  const plain = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const at = plain(text).indexOf(plain(key));
  if (at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark className="emphasis">{text.slice(at, at + key.length)}</mark>
      {text.slice(at + key.length)}
    </>
  );
}

/**
 * The whole script, readable without a click: the text the voice reads, the story beats, the cast, the claims
 * to be checked (the shots are in « Scènes », #291). The warnings are the engine's (``script_check``): the
 * front counts words with the editor's rule and invents no rule of its own.
 */
export function ScriptReader({
  detail,
  busy,
  onEdit,
  onReview,
  onRewriteDuration,
}: {
  detail: RunDetail;
  busy: boolean;
  onEdit: () => void;
  /** Reads the script again (paid: the page confirms the cost first). */
  onReview?: () => void;
  /** Writes the script again for another duration (paid: the page confirms the plan first). */
  onRewriteDuration?: (duration: [number, number]) => void;
}) {
  const [kept, setKept] = useState(false); // « Garder ce script »: a display choice, nothing is sent
  const scenes = detail.scenes ?? [];
  const cast = detail.cast ?? [];
  // A run too old for the scene board has no other place to read its shots: the « Plan » stays here for it (#291).
  const boardless =
    !scenes.every((scene) => scene.states) || !(detail.stages ?? []).some((stage) => stage.stage === "cast");
  const names = new Map(cast.map((c) => [c.id, c.name || c.id]));
  const counts = scenes.map((scene) => spokenWords(scene.text).length);
  const total = counts.reduce((sum, n) => sum + n, 0);
  const check = detail.script_check;
  const [low, high] = detail.target_duration ?? [];
  const target = low !== undefined && high !== undefined ? `cible ${low}-${high} s` : null;
  const review = detail.review;
  const fit = detail.fit;
  const off = check?.duration_off ?? null;
  const verdict = fit?.verdict && fit.verdict !== "ok" ? fit.verdict : off;
  const suggested = fit?.suggested?.length === 2 ? (fit.suggested as [number, number]) : null;
  const wanted = `${low}-${high} s`;
  const essentials = detail.essentials ?? [];
  const issuesOf = (index: number) => (review?.issues ?? []).filter((issue) => issue.scene === index);
  const goTo = (index: number) =>
    document.getElementById(`script-scene-${index}`)?.scrollIntoView?.({ behavior: "smooth", block: "center" });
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
          <button disabled={busy} onClick={onEdit}>
            Modifier le script
          </button>
          {busy ? <p className="small muted">Une tâche est en cours sur cette vidéo.</p> : null}
        </div>
      </div>

      <section className="script-duration" aria-label="Durée du script">
        {verdict && !kept ? (
          <div className="warn small">
            <p>
              {fit && fit.verdict !== "ok" && suggested ? (
                <>
                  Ce sujet demanderait <strong>{suggested[0]}-{suggested[1]} s</strong> pour être clair (durée visée :{" "}
                  {wanted}). {fit.reason}
                </>
              ) : (
                <>
                  Le script est {verdict === "too_long" ? "plus long" : "plus court"} que la durée visée ({wanted}) de
                  plus de 15 % : ~{Math.round(check?.duration ?? 0)} s.
                </>
              )}
            </p>
            {suggested && onRewriteDuration ? (
              <button disabled={busy} onClick={() => onRewriteDuration(suggested)}>
                Réécrire en {suggested[0]}-{suggested[1]} s
              </button>
            ) : null}{" "}
            <button onClick={() => setKept(true)}>Garder ce script</button>
          </div>
        ) : (
          <p className="small muted">
            Durée visée {wanted}
            {detail.own_duration ? " (propre à cette vidéo)" : ""}
            {check?.valid && check.duration != null ? ` · script ~${Math.round(check.duration)} s` : ""}
          </p>
        )}
      </section>

      {check && !check.valid ? <p className="error small">{check.error}</p> : null}
      {check?.valid && (check.problems ?? []).length ? (
        <ul className="warn small" aria-label="Avertissements sur le script">
          {(check.problems ?? []).map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      <section className="script-review" aria-label="Relecture du script">
        <h4>Relecture</h4>
        {review ? (
          <>
            <p className="small">{review.summary}</p>
            {review.outdated ? <p className="warn small">Le texte a changé depuis la relecture.</p> : null}
            {review.rewritten ? (
              <p className="small muted">Réécrit automatiquement après une première relecture.</p>
            ) : null}
            {review.clear && !(review.issues ?? []).length && !(review.missed ?? []).length ? (
              <p className="small">Aucun point à corriger.</p>
            ) : null}
            {(review.issues ?? []).length ? (
              <ul className="warn small" aria-label="Points de la relecture">
                {(review.issues ?? []).map((issue) => (
                  <li key={`${issue.scene}-${issue.kind}-${issue.explanation}`}>
                    <button className="link" onClick={() => goTo(issue.scene)}>
                      Scène {sceneNumber(issue.scene)}
                    </button>{" "}
                    <span className="pill">{issue.kind_label}</span> {issue.explanation}
                    {issue.suggestion ? <span className="muted"> Piste : {issue.suggestion}</span> : null}
                  </li>
                ))}
              </ul>
            ) : null}
            {(review.missed ?? []).length ? (
              <ul className="warn small" aria-label="Informations non comprises">
                {(review.missed ?? []).map((fact) => (
                  <li key={fact}>Pas comprise à l'écoute : {fact}</li>
                ))}
              </ul>
            ) : null}
          </>
        ) : (
          <p className="small muted">Pas de relecture pour ce script.</p>
        )}
        {onReview ? (
          <button disabled={busy} onClick={onReview}>
            Relire
          </button>
        ) : null}
        <p className="small muted">Ces remarques sont des avertissements : elles ne bloquent pas la validation.</p>
      </section>

      {essentials.length ? (
        <>
          <h4>Ce que le spectateur doit comprendre</h4>
          <ul className="script-essentials">
            {essentials.map((item) => (
              <li key={item.fact} className="small">
                {item.fact}{" "}
                {(item.scenes ?? []).map((index) => (
                  <button key={index} className="link" onClick={() => goTo(index)}>
                    Scène {sceneNumber(index)}
                  </button>
                ))}
              </li>
            ))}
          </ul>
        </>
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
          <li
            key={scene.index}
            id={`script-scene-${scene.index}`}
            className="script-scene"
            aria-label={`Scène ${sceneNumber(scene.index)} du script`}
          >
            <p className="small">
              <strong>Scène {sceneNumber(scene.index)}</strong>
              {scene.beat ? <span className="pill">{BEAT_LABELS[scene.beat] ?? scene.beat}</span> : null}
              <span className={overLimit(i) ? "error" : "muted"}>
                {" "}
                {counts[i]} mots{overLimit(i) ? " : trop long" : ""}
              </span>
            </p>
            {issuesOf(i).map((issue) => (
              <span key={issue.explanation} className="pill warn">
                {issue.kind_label}
              </span>
            ))}
            <p className="spoken">{highlighted(spokenText(scene.text), scene.emphasis)}</p>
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
            {boardless && scene.shot ? (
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
