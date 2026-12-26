import { useState } from "react";
import type { RunDetail, ScriptSaved } from "../../api/client";
import { sceneNumber } from "../../format";
import { BEAT_LABELS, CAMERA_LABELS } from "../../labels";
import { hookWords, spokenText, spokenWords } from "../../shared/Editors";
import { Button, LinkButton } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Badge } from "../../ui/Badge";
import { DeliveryPicker } from "../../shared/Delivery";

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

export const count = (n: number, noun: string) => `${n} ${noun}${n > 1 ? "s" : ""}`;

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
  reviewing,
  onRewriteDuration,
  reviewOpen,
  onToggleReview,
  beforeSave,
  onSaved,
}: {
  detail: RunDetail;
  busy: boolean;
  onEdit: () => void;
  /** Reads the script again (paid: the page confirms the cost first). */
  onReview?: () => void;
  /** The reading is running. */
  reviewing?: boolean;
  /** Writes the script again for another duration (paid: the page confirms the plan first). */
  onRewriteDuration?: (duration: [number, number]) => void;
  /** « Relecture » is folded unless the page opens it (a review the person asked for). */
  reviewOpen?: boolean;
  onToggleReview?: (open: boolean) => void;
  /** For what is saved from the reading: the intonation of a scene. */
  beforeSave?: () => Promise<boolean>;
  onSaved?: (result: ScriptSaved) => void;
}) {
  const [kept, setKept] = useState(false); // « Garder ce script »: a display choice, nothing is sent
  const scenes = detail.scenes ?? [];
  const cast = detail.cast ?? [];
  // A run too old for the scene board has no other place to read its shots: the « Plan » stays here for it (#291).
  const boardless =
    !scenes.every((scene) => scene.states) || !(detail.stages ?? []).some((stage) => stage.stage === "cast");
  const names = new Map(cast.map((c) => [c.id, c.name || c.id]));
  const counts = scenes.map((scene, i) => (i === 0 ? hookWords : spokenWords)(scene.text).length);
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
  const remarks = (review?.issues ?? []).length + (review?.missed ?? []).length;
  const reviewState = !review ? "pas encore faite" : remarks ? count(remarks, "remarque") : "aucune remarque";
  const issuesOf = (index: number) => (review?.issues ?? []).filter((issue) => issue.scene === index);
  const goTo = (index: number) =>
    document.getElementById(`script-scene-${index}`)?.scrollIntoView?.({ behavior: "smooth", block: "center" });
  const overLimit = (index: number) =>
    counts[index] > (index === 0 ? detail.max_hook_words || Infinity : detail.max_scene_words || Infinity);

  const plan = detail.plan ?? [];

  return (
    <div className="script-reader">
      {plan.length ? (
        <section aria-label="Construction">
          <h4>Construction</h4>
          <ul className="script-essentials">
            {plan.map((idea) => (
              <li key={idea.label} className="small">
                <strong>{idea.label}</strong> : {idea.sentence}{" "}
                {(idea.scenes ?? []).map((index) => (
                  <LinkButton key={index} onClick={() => goTo(index)}>
                    Scène {sceneNumber(index)}
                  </LinkButton>
                ))}
                {idea.warning ? <div className="warn">{idea.warning}</div> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <div className="script-head">
        <div>
          <p className="small muted">
            {check?.valid && check.duration != null ? `~${Math.round(check.duration)} s` : "durée inconnue"} · {total} mots
            {target ? ` (${target})` : ""}
          </p>
        </div>
        <div>
          <Button disabled={busy} onClick={onEdit}>
            Modifier le script
          </Button>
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
              <Button disabled={busy} onClick={() => onRewriteDuration(suggested)}>
                Réécrire en {suggested[0]}-{suggested[1]} s
              </Button>
            ) : null}{" "}
            <Button onClick={() => setKept(true)}>Garder ce script</Button>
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
        <Disclosure open={reviewOpen ?? false} onToggle={(e) => onToggleReview?.(e.currentTarget.open)} title={<>
          Relecture · {reviewState}
          {review?.outdated ? " · texte modifié depuis" : ""}
        </>}>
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
                    <LinkButton onClick={() => goTo(issue.scene)}>
                      Scène {sceneNumber(issue.scene)}
                    </LinkButton>{" "}
                    <Badge>{issue.kind_label}</Badge> {issue.explanation}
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
          <Button busy={reviewing} disabled={busy} onClick={onReview}>
            Relire
          </Button>
        ) : null}
        <p className="small muted">Ces remarques sont des avertissements : elles ne bloquent pas la validation.</p>
        </Disclosure>
      </section>

      {essentials.length ? (
        <Disclosure title={<>Ce que le spectateur doit comprendre · {count(essentials.length, "point")}</>}>
          <ul className="script-essentials">
            {essentials.map((item) => (
              <li key={item.fact} className="small">
                {item.fact}{" "}
                {(item.scenes ?? []).map((index) => (
                  <LinkButton key={index} onClick={() => goTo(index)}>
                    Scène {sceneNumber(index)}
                  </LinkButton>
                ))}
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}

      <h4>Scènes</h4>
      {detail.delivery_supported === false ? (
        <p className="small muted">Intonations ignorées : le modèle de voix utilisé, ou la voix de secours, ne les joue pas.</p>
      ) : null}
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
              {scene.beat ? <Badge>{BEAT_LABELS[scene.beat] ?? scene.beat}</Badge> : null}
              <span className={overLimit(i) ? "error" : "muted"}>
                {" "}
                {counts[i]} mots{overLimit(i) ? " : trop long" : ""}
              </span>
            </p>
            {issuesOf(i).map((issue) => (
              <Badge key={issue.explanation} tone="attention">
                {issue.kind_label}
              </Badge>
            ))}
            <p className="spoken">{highlighted(spokenText(scene.text), scene.emphasis)}</p>
            {(detail.deliveries ?? []).length ? (
              <DeliveryPicker detail={detail} scene={scene} busy={busy} beforeSave={beforeSave} onSaved={onSaved} />
            ) : null}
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
              <Disclosure className="shot-plan" title="Plan" summaryProps={{ "className": "small" }}>
                <dl className="shot">
                  <dt>Image de départ</dt>
                  <dd>
                    {scene.shot.frame}
                    {scene.image_prompt ? <Badge>prompt modifié à la main</Badge> : null}
                  </dd>
                  <dt>Animation</dt>
                  <dd>
                    {scene.shot.motion || "non écrite"}
                    {scene.motion_prompt ? <Badge>prompt modifié à la main</Badge> : null}
                  </dd>
                  <dt>Caméra</dt>
                  <dd>{CAMERA_LABELS[scene.shot.camera ?? ""] ?? scene.shot.camera}</dd>
                  <dt>Lumière</dt>
                  <dd>{scene.shot.light}</dd>
                </dl>
              </Disclosure>
            ) : null}
          </li>
        ))}
      </ol>

      {detail.angle ? (
        <p className="small muted brief">
          Angle : <span className="brief-text">{detail.angle}</span>
        </p>
      ) : null}
      {detail.context ? (
        <p className="small muted brief">
          Contexte (non vérifié) : <span className="brief-text">{detail.context}</span>
        </p>
      ) : null}
      {detail.brief ? (
        <p className="small muted brief">
          Angle demandé : <span className="brief-text">{detail.brief}</span>
        </p>
      ) : null}
    </div>
  );
}
