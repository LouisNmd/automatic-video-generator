import { useEffect, useRef, useState } from "react";
import { api, json, type CastView, type ScriptCheck, type ScriptPatch, type ScriptSaved, type SceneView } from "../api/client";
import { formatUsd, sceneNumber } from "../format";

export const CAMERAS: Record<string, string> = {
  static: "plan fixe",
  slow_push_in: "lente avancée",
  slow_pull_out: "lent recul",
  slow_pan: "lent panoramique",
  crash_zoom: "zoom brusque (révélation)",
};

/** Checks a pending correction as it is typed (rules of a good short, estimated duration). */
function useLiveCheck(run: string, patch: ScriptPatch | null) {
  const [check, setCheck] = useState<ScriptCheck | null>(null);
  const key = JSON.stringify(patch);
  useEffect(() => {
    if (!patch) return;
    const timer = window.setTimeout(() => {
      api<ScriptCheck>(`/api/runs/${encodeURIComponent(run)}/script/check`, json("POST", patch)).then(setCheck, () => undefined);
    }, 400);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, key]);
  return check;
}

function CheckResult({ check }: { check: ScriptCheck | null }) {
  if (!check) return null;
  if (!check.valid) return <p className="error small">{check.error}</p>;
  return (
    <div className="small">
      {check.duration !== null && check.duration !== undefined ? <span className="muted">Durée estimée : {check.duration} s. </span> : null}
      {(check.problems ?? []).length ? (
        <ul className="warn">
          {(check.problems ?? []).map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      ) : (
        <span className="ok">Règles du format respectées.</span>
      )}
    </div>
  );
}

/** What the next run of the stage will redo after a correction, and its cost. */
export function SavedNotice({ saved }: { saved: ScriptSaved | null }) {
  if (!saved) return null;
  const items = saved.plan.items ?? [];
  const clips = saved.clip_plan?.items ?? [];
  return (
    <div className="small notice">
      <p>
        Enregistré.{" "}
        {items.length
          ? `À la prochaine relance : ${items.map((i) => i.label).join(" ; ")} (≈ ${formatUsd(saved.plan.usd_high)}).`
          : "Rien de payant à refaire."}
      </p>
      {clips.length ? (
        <p>
          Clips à refaire à la prochaine animation : {clips.map((i) => i.label).join(" ; ")} (≈ {formatUsd(saved.clip_plan?.usd_high)}).
        </p>
      ) : null}
    </div>
  );
}

interface EditorProps<T> {
  run: string;
  value: T;
  castIds?: string[];
  onSaved: (saved: ScriptSaved) => void;
  onCancel: () => void;
  disabled?: boolean;
  /** Asked before saving; false cancels the save (the stage being edited is already validated). */
  beforeSave?: () => Promise<boolean>;
}

/** The prompt field of a scene patch: nothing when unchanged, "" to give back the generated prompt. */
function promptChange(
  draft: string,
  start: string,
  generated: string | null | undefined,
  field: "image_prompt" | "motion_prompt",
): Partial<Record<"image_prompt" | "motion_prompt", string>> {
  if (draft === start) return {};
  return { [field]: draft === (generated ?? "") ? "" : draft };
}

/** The text the voice reads: audio tags such as [sighs] are directions, not spoken. */
export function spokenText(text: string): string {
  return text.replace(/\s*\[[^\]]*\]/g, "").trim();
}

/** Words the voice reads in a text: audio tags such as [sighs] are directions, not words. */
export function spokenWords(text: string): string[] {
  return spokenText(text).split(/\s+/).filter(Boolean);
}

/** What the editor starts from for a prompt: the one the user wrote, else the generated one. */
function startOf(stored: string | null | undefined, generated: string | null | undefined): string {
  return stored ?? generated ?? "";
}

/** The fields of one scene the editor changes. */
interface SceneDraft {
  text: string;
  /** Mot clé de la scène (facultatif). */
  emphasis: string;
  /** Image de départ : ce que l'on voit à la première image. */
  frame: string;
  /** Animation : ce qui se passe pendant la scène. */
  shotMotion: string;
  camera: string;
  light: string;
  characters: string[];
  /** Prompt complet de l'image clé (replié dans l'éditeur). */
  imagePrompt: string;
  /** Prompt complet de l'animation (replié dans l'éditeur). */
  motionPrompt: string;
}

const PALETTE_LABELS: Record<string, string> = {
  warm: "chaude (pêche, ocre, orange brûlé)",
  cold: "froide (neige, nuit, mer, une seule source chaude)",
};

export const EMOTION_LABELS: Record<string, string> = {
  awe: "Émerveillement",
  surprise: "Surprise",
  tension: "Tension",
};

/** Everything the texts of a run hold, edited together. */
export interface TextsValue {
  title: string;
  description: string;
  hashtags: string[];
  setting: string;
  palette: string;
  /** ``awe`` / ``surprise`` / ``tension``, or "" for an older script that has none (#114). */
  emotion: string;
  scenes: SceneView[];
}

function draftOf(scene: SceneView): SceneDraft {
  return {
    text: scene.text,
    emphasis: scene.emphasis ?? "",
    frame: scene.shot?.frame ?? "",
    shotMotion: scene.shot?.motion ?? "",
    camera: scene.shot?.camera ?? "static",
    light: scene.shot?.light ?? "",
    characters: scene.shot?.characters ?? [],
    imagePrompt: startOf(scene.image_prompt, scene.image_prompt_default),
    motionPrompt: startOf(scene.motion_prompt, scene.motion_prompt_default),
  };
}

/**
 * Every text of a run in one view, saved with one click: title, publication, mood, and each scene's
 * text, shot and prompts. The scenes stay in place: nothing is added, removed or reordered.
 */
export function TextsEditor({
  run,
  value,
  castIds = [],
  clipPrice,
  onRewrite,
  proposal,
  onSaved,
  onCancel,
  disabled,
  beforeSave,
}: EditorProps<TextsValue> & {
  /** Price of the animation model per second, as shown ("0,0800 $/s"); empty when unknown. */
  clipPrice?: string;
  /** Asks Claude for a new animation of one scene (scene index, free hint). The result comes back as ``proposal``. */
  onRewrite?: (scene: number, hint: string) => void;
  /** The animation Claude proposed for a scene: put in the draft, saved only with « Enregistrer les textes ». */
  proposal?: { scene: number; motion: string; seq: number } | null;
}) {
  const [title, setTitle] = useState(value.title);
  const [description, setDescription] = useState(value.description);
  const [hashtags, setHashtags] = useState(value.hashtags.join(" "));
  const [setting, setSetting] = useState(value.setting);
  const [palette, setPalette] = useState(value.palette || "warm");
  const [emotion, setEmotion] = useState(value.emotion || "");
  const [scenes, setScenes] = useState<SceneDraft[]>(() => value.scenes.map(draftOf));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [hints, setHints] = useState<Record<number, string>>({});

  const change = (i: number, changes: Partial<SceneDraft>) =>
    setScenes((list) => list.map((draft, j) => (j === i ? { ...draft, ...changes } : draft)));

  // A new proposal (its seq) is put in the draft once, during render: the draft stays free to change afterwards.
  const [appliedSeq, setAppliedSeq] = useState<number | null>(null);
  if (proposal && proposal.seq !== appliedSeq) {
    setAppliedSeq(proposal.seq);
    const at = value.scenes.findIndex((scene) => scene.index === proposal.scene);
    if (at >= 0) {
      setScenes((list) => list.map((draft, j) => (j === at ? { ...draft, shotMotion: proposal.motion } : draft)));
      setNotice(`Proposition de Claude pour la scène ${proposal.scene + 1} : relisez-la, puis enregistrez les textes.`);
    }
  }

  const patch: ScriptPatch = {
    title,
    description,
    hashtags: hashtags.split(/[\s,]+/).filter(Boolean),
    setting,
    palette,
    // Sent only when it changed: an older script without an emotion is left as it is.
    emotion: emotion !== (value.emotion || "") ? emotion : undefined,
    scenes: value.scenes.map((scene, i) => {
      const draft = scenes[i];
      // A prompt is sent only when it changed; a prompt equal to the generated one gives the generated one back.
      return {
        index: scene.index,
        text: draft.text,
        // Only a changed key word is sent ("" removes it).
        ...(draft.emphasis.trim() !== (scene.emphasis ?? "") ? { emphasis: draft.emphasis.trim() } : {}),
        shot: scene.shot
          ? {
              frame: draft.frame,
              motion: draft.shotMotion,
              camera: draft.camera as never,
              light: draft.light,
              characters: draft.characters,
            }
          : null,
        ...promptChange(draft.imagePrompt, startOf(scene.image_prompt, scene.image_prompt_default), scene.image_prompt_default, "image_prompt"),
        ...promptChange(draft.motionPrompt, startOf(scene.motion_prompt, scene.motion_prompt_default), scene.motion_prompt_default, "motion_prompt"),
      };
    }),
    cast: [],
  };
  const check = useLiveCheck(run, patch);

  /** Gives back the text the script had before the first app edit, for this scene only. */
  const restoreText = (i: number) => {
    setError(null);
    api<{ scenes?: { text?: string }[] }>(`/api/runs/${encodeURIComponent(run)}/script/original`).then(
      (original) => {
        const originalText = original.scenes?.[value.scenes[i].index]?.text;
        if (originalText === undefined) setError("Pas de texte d'origine pour cette scène");
        else {
          change(i, { text: originalText });
          setNotice("Texte d'origine rétabli : enregistrez pour le garder.");
        }
      },
      (e: Error) => setError(e.message),
    );
  };

  const save = async () => {
    if (beforeSave && !(await beforeSave())) return;
    await api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(onSaved, (e: Error) =>
      setError(e.message),
    );
  };

  return (
    <div className="editor texts">
      <h4>Publication</h4>
      <label>
        Titre
        <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label>
        Description
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} />
      </label>
      <label>
        Hashtags (séparés par des espaces)
        <input value={hashtags} onChange={(e) => setHashtags(e.target.value)} />
      </label>

      <h4>Ambiance</h4>
      <label>
        Époque et lieu (en anglais)
        <input value={setting} onChange={(e) => setSetting(e.target.value)} />
      </label>
      <label>
        Palette
        <select value={palette} onChange={(e) => setPalette(e.target.value)}>
          {Object.entries(PALETTE_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <label>
        Émotion visée
        <select value={emotion} onChange={(e) => setEmotion(e.target.value)}>
          <option value="">Aucune (ancien script)</option>
          {Object.entries(EMOTION_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <h4>Scènes</h4>
      {value.scenes.map((scene, i) => {
        const draft = scenes[i];
        return (
          <fieldset key={scene.index} className="scene-texts">
            <legend>
              Scène {sceneNumber(scene.index)} · {spokenWords(draft.text).length} mots
            </legend>
            <label>
              Texte lu
              <textarea value={draft.text} onChange={(e) => change(i, { text: e.target.value })} rows={2} />
            </label>
            <label>
              Mot clé (facultatif, 3 mots au plus, tel qu'écrit dans le texte)
              <input value={draft.emphasis} onChange={(e) => change(i, { emphasis: e.target.value })} />
            </label>
            <p className="small muted">
              Il s'affiche d'une autre couleur dans les sous-titres, avec un bref zoom et un son d'impact.
            </p>
            <p className="small">
              <button className="small" disabled={disabled} onClick={() => restoreText(i)}>
                Revenir au texte d'origine
              </button>
            </p>
            <fieldset className="shot-block">
              <legend>1. Image de départ</legend>
              {scene.shot ? (
                <>
                  <label>
                    Ce que l'on voit à la première image (en anglais)
                    <textarea value={draft.frame} onChange={(e) => change(i, { frame: e.target.value })} rows={2} />
                  </label>
                  <div className="row">
                    <label>
                      Caméra
                      <select value={draft.camera} onChange={(e) => change(i, { camera: e.target.value })}>
                        {Object.entries(CAMERAS).map(([k, label]) => (
                          <option key={k} value={k}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Lumière
                      <input value={draft.light} onChange={(e) => change(i, { light: e.target.value })} />
                    </label>
                  </div>
                  <fieldset className="row">
                    <legend>Personnages présents</legend>
                    {castIds.map((id) => (
                      <label key={id}>
                        <input
                          type="checkbox"
                          checked={draft.characters.includes(id)}
                          onChange={() =>
                            change(i, {
                              characters: draft.characters.includes(id)
                                ? draft.characters.filter((x) => x !== id)
                                : [...draft.characters, id],
                            })
                          }
                        />{" "}
                        {id}
                      </label>
                    ))}
                  </fieldset>
                </>
              ) : null}
              <p className="small muted">
                Modifier l'image redessine l'image clé (payant) et refait son clip à l'animation.
              </p>
              <details>
                <summary className="small">Prompt complet de l'image</summary>
                <label>
                  Prompt de l'image clé (en anglais)
                  <textarea value={draft.imagePrompt} onChange={(e) => change(i, { imagePrompt: e.target.value })} rows={4} />
                </label>
              </details>
            </fieldset>

            <fieldset className="shot-block">
              <legend>2. Animation</legend>
              <label>
                Ce qui se passe pendant la scène, de l'image de départ à la pose finale (en anglais)
                <textarea value={draft.shotMotion} onChange={(e) => change(i, { shotMotion: e.target.value })} rows={3} />
              </label>
              {draft.shotMotion.trim() ? null : (
                <p className="small">Pas de mouvement écrit : le clip garde l'ancien prompt à petits mouvements.</p>
              )}
              <p className="small muted">
                Modifier l'animation ne refait que le clip{clipPrice ? ` (${clipPrice}, à l'animation)` : " (payant, à l'animation)"} ;
                l'image reste.
              </p>
              {onRewrite ? (
                <div className="rewrite">
                  <label className="small">
                    Consigne pour Claude (facultatif, 300 caractères au plus)
                    <input
                      type="text"
                      maxLength={300}
                      value={hints[i] ?? ""}
                      onChange={(e) => setHints((list) => ({ ...list, [i]: e.target.value }))}
                    />
                  </label>
                  <button className="small" disabled={disabled} onClick={() => onRewrite(scene.index, hints[i] ?? "")}>
                    Réécrire l'animation avec Claude
                  </button>
                  <p className="small muted">
                    La proposition remplace le texte de l'animation ici ; rien n'est enregistré avant « Enregistrer les textes ».
                  </p>
                </div>
              ) : null}
              <details>
                <summary className="small">Prompt complet de l'animation</summary>
                <label>
                  Prompt du mouvement du clip (en anglais)
                  <textarea value={draft.motionPrompt} onChange={(e) => change(i, { motionPrompt: e.target.value })} rows={3} />
                </label>
              </details>
            </fieldset>
            <p className="small">
              <button
                className="small"
                disabled={disabled}
                onClick={() =>
                  change(i, { imagePrompt: scene.image_prompt_default ?? "", motionPrompt: scene.motion_prompt_default ?? "" })
                }
              >
                Revenir aux prompts générés
              </button>
            </p>
          </fieldset>
        );
      })}
      <p className="small muted">
        Les personnages du plan restent envoyés comme références. Modifier l'image redessine l'image clé et son clip ;
        modifier l'animation ne refait que le clip. Une modification du texte lu refait toute la voix.
      </p>
      <CheckResult check={check} />
      {notice ? <p className="small muted">{notice}</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <button className="primary" onClick={save} disabled={disabled || check?.valid === false}>
          Enregistrer les textes
        </button>
        <button onClick={onCancel}>Annuler</button>
      </div>
    </div>
  );
}

export function LookEditor({ run, value, onSaved, onCancel, disabled, beforeSave }: EditorProps<CastView>) {
  const [look, setLook] = useState(value.look ?? "");
  const [error, setError] = useState<string | null>(null);
  const patch: ScriptPatch = { scenes: [], cast: [{ id: value.id, look }] };
  const save = async () => {
    if (beforeSave && !(await beforeSave())) return;
    await api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(onSaved, (e: Error) =>
      setError(e.message),
    );
  };
  return (
    <div className="editor">
      <label>
        Apparence (en anglais)
        <textarea value={look} onChange={(e) => setLook(e.target.value)} rows={3} />
      </label>
      <p className="small muted">Changer l'apparence redessine le personnage et tous les plans où il apparaît.</p>
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <button className="primary" onClick={save} disabled={disabled}>
          Enregistrer
        </button>
        <button onClick={onCancel}>Annuler</button>
      </div>
    </div>
  );
}


/** Drop zone (and file picker) that replaces an image of the run; a hand-dropped image always wins. */
export function ImageDrop({
  url,
  disabled,
  onDone,
  beforeSave,
  label = "Remplacer l'image…",
  children,
}: {
  url: string;
  disabled?: boolean;
  onDone: () => void;
  /** The text of the button that opens the file chooser. */
  label?: string;
  /** Asked before replacing the image; false cancels (the stage is already validated). */
  beforeSave?: () => Promise<boolean>;
  children: React.ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (file: File | undefined) => {
    if (!file || disabled) return;
    setError(null);
    if (beforeSave && !(await beforeSave())) return;
    try {
      await api(url, { method: "PUT", body: file, headers: { "Content-Type": file.type || "application/octet-stream" } });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <div
      className={over ? "drop drop-over" : "drop"}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        void send(e.dataTransfer.files[0]);
      }}
    >
      {children}
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => void send(e.target.files?.[0])} />
      <button className="link small" disabled={disabled} onClick={() => input.current?.click()}>
        {label}
      </button>
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
