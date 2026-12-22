import { VoiceImpactNotice } from "./VoiceImpactNotice";
import { useEffect, useRef, useState } from "react";
import { api, json, type CastView, type ScriptCheck, type ScriptPatch, type ScriptSaved, type SceneView } from "../api/client";
import { useUnsaved } from "./drafts";
import { formatUsd, sceneNumber } from "../format";
import { Field } from "./Field";
import { TextArea } from "./TextArea";

/** Checks a pending correction as it is typed (rules of a good short, estimated duration). */
export function useLiveCheck(run: string, patch: ScriptPatch | null) {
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

/** The text the voice reads: audio tags such as [sighs] are directions, not spoken. */
export function spokenText(text: string): string {
  return text.replace(/\s*\[[^\]]*\]/g, "").trim();
}

/** Words the voice reads in a text: audio tags such as [sighs] are directions, not words. */
export function spokenWords(text: string): string[] {
  return spokenText(text).split(/\s+/).filter(Boolean);
}

/** The fields of one scene the editor changes. */
interface SceneDraft {
  text: string;
  /** Mot clé de la scène (facultatif). */
  emphasis: string;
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
  };
}

/**
 * Every text of a run in one view, saved with one click: title, publication, mood, and each scene's
 * text and key word. What is seen and what moves is edited in « Scènes » (#291). The scenes stay in place: nothing is added, removed or reordered.
 */
export function TextsEditor({
  run,
  value,
  onSaved,
  onCancel,
  disabled,
  beforeSave,
}: EditorProps<TextsValue>) {
  const [title, setTitle] = useState(value.title);
  const [description, setDescription] = useState(value.description);
  const [hashtags, setHashtags] = useState(value.hashtags.join(" "));
  const [setting, setSetting] = useState(value.setting);
  const [palette, setPalette] = useState(value.palette || "warm");
  const [emotion, setEmotion] = useState(value.emotion || "");
  const [scenes, setScenes] = useState<SceneDraft[]>(() => value.scenes.map(draftOf));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const change = (i: number, changes: Partial<SceneDraft>) =>
    setScenes((list) => list.map((draft, j) => (j === i ? { ...draft, ...changes } : draft)));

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
      return {
        index: scene.index,
        text: draft.text,
        // Only a changed key word is sent ("" removes it).
        ...(draft.emphasis.trim() !== (scene.emphasis ?? "") ? { emphasis: draft.emphasis.trim() } : {}),
      };
    }),
    cast: [],
  };
  const check = useLiveCheck(run, patch);
  const [agreed, setAgreed] = useState(false);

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
    if (beforeSave && !(await beforeSave())) return false;
    return api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", { ...patch, ...(agreed && check?.voice?.silent ? { silent_voice: true } : {}) })).then(
      (result) => {
        onSaved(result);
        return true;
      },
      (e: Error) => {
        setError(e.message);
        return false;
      },
    );
  };
  const dirty =
    title !== value.title ||
    description !== value.description ||
    hashtags !== value.hashtags.join(" ") ||
    setting !== value.setting ||
    palette !== (value.palette || "warm") ||
    emotion !== (value.emotion || "") ||
    JSON.stringify(scenes) !== JSON.stringify(value.scenes.map(draftOf));
  useUnsaved("texts", dirty, save, onCancel);

  return (
    <div className="editor texts">
      <h4>Publication</h4>
      <Field label="Titre">
        <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <Field label="Description">
        <TextArea value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <Field label="Hashtags" hint="Séparés par des espaces">
        <input value={hashtags} onChange={(e) => setHashtags(e.target.value)} />
      </Field>

      <h4>Ambiance</h4>
      <Field label="Époque et lieu" hint="En anglais">
        <input value={setting} onChange={(e) => setSetting(e.target.value)} />
      </Field>
      <Field label="Palette">
        <select value={palette} onChange={(e) => setPalette(e.target.value)}>
          {Object.entries(PALETTE_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </Field>

      <Field label="Émotion visée">
        <select value={emotion} onChange={(e) => setEmotion(e.target.value)}>
          <option value="">Aucune (ancien script)</option>
          {Object.entries(EMOTION_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </Field>

      <h4>Scènes</h4>
      {value.scenes.map((scene, i) => {
        const draft = scenes[i];
        return (
          <fieldset key={scene.index} className="scene-texts">
            <legend>
              Scène {sceneNumber(scene.index)} · {spokenWords(draft.text).length} mots
            </legend>
            <Field label="Texte lu">
              <TextArea value={draft.text} onChange={(e) => change(i, { text: e.target.value })} />
            </Field>
            <Field label="Mot clé (facultatif)" hint="3 mots au plus, tel qu'écrit dans le texte">
              <input value={draft.emphasis} onChange={(e) => change(i, { emphasis: e.target.value })} />
            </Field>
            <p className="small">
              <button className="small" disabled={disabled} onClick={() => restoreText(i)}>
                Revenir au texte d'origine
              </button>
            </p>
          </fieldset>
        );
      })}
      <p className="small muted">
        Une modification du texte lu refait toute la voix. L'image de départ et l'animation de chaque scène se modifient à
        l'étape « Scènes ».
      </p>
      <CheckResult check={check} />
      <VoiceImpactNotice impact={check?.voice ?? null} agreed={agreed} onChange={setAgreed} />
      {notice ? <p className="small muted">{notice}</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <button className="primary" onClick={() => void save()} disabled={disabled || check?.valid === false}>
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
    if (beforeSave && !(await beforeSave())) return false;
    return api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(
      (result) => {
        onSaved(result);
        return true;
      },
      (e: Error) => {
        setError(e.message);
        return false;
      },
    );
  };
  useUnsaved(`look:${value.id}`, look !== (value.look ?? ""), save, onCancel);
  return (
    <div className="editor">
      <Field label="Apparence" hint="En anglais">
        <TextArea value={look} onChange={(e) => setLook(e.target.value)} />
      </Field>
      <p className="small muted">Changer l'apparence redessine le personnage et tous les plans où il apparaît.</p>
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <button className="primary" onClick={() => void save()} disabled={disabled}>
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
