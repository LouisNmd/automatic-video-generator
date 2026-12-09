import { useEffect, useRef, useState } from "react";
import { api, json, type CastView, type ScriptCheck, type ScriptPatch, type ScriptSaved, type SceneView } from "../api/client";
import { formatUsd } from "../format";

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

/** What the next "Reprendre" will redo after a correction, and its cost. */
export function SavedNotice({ saved }: { saved: ScriptSaved | null }) {
  if (!saved) return null;
  const items = saved.plan.items ?? [];
  return (
    <p className="small notice">
      Enregistré.{" "}
      {items.length
        ? `Au prochain « Reprendre » : ${items.map((i) => i.label).join(" ; ")} (≈ ${formatUsd(saved.plan.usd_high)}).`
        : "Rien de payant à refaire."}
    </p>
  );
}

interface EditorProps<T> {
  run: string;
  value: T;
  castIds?: string[];
  onSaved: (saved: ScriptSaved) => void;
  onCancel: () => void;
  disabled?: boolean;
}

/** Text and shot of one scene (the scene stays in place: no adding, removing or reordering). */
/** What the editor starts from for a prompt: the one the user wrote, else the generated one. */
function startOf(stored: string | null | undefined, generated: string | null | undefined): string {
  return stored ?? generated ?? "";
}

export function SceneEditor({ run, value, castIds = [], onSaved, onCancel, disabled }: EditorProps<SceneView>) {
  const [text, setText] = useState(value.text);
  const [action, setAction] = useState(value.shot?.action ?? "");
  const [camera, setCamera] = useState(value.shot?.camera ?? "static");
  const [light, setLight] = useState(value.shot?.light ?? "");
  const [characters, setCharacters] = useState<string[]>(value.shot?.characters ?? []);
  const [imagePrompt, setImagePrompt] = useState(startOf(value.image_prompt, value.image_prompt_default));
  const [motionPrompt, setMotionPrompt] = useState(startOf(value.motion_prompt, value.motion_prompt_default));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const patch: ScriptPatch = {
    scenes: [
      {
        index: value.index,
        text,
        shot: value.shot ? { action, camera: camera as never, light, characters } : null,
        // A prompt is sent only when it changed; a prompt equal to the generated one gives the generated one back.
        ...promptChange(imagePrompt, startOf(value.image_prompt, value.image_prompt_default), value.image_prompt_default, "image_prompt"),
        ...promptChange(motionPrompt, startOf(value.motion_prompt, value.motion_prompt_default), value.motion_prompt_default, "motion_prompt"),
      },
    ],
    cast: [],
  };
  /** Gives back the text the script had before the first app edit (this scene only). */
  const restoreText = () => {
    setError(null);
    api<{ scenes?: { text?: string }[] }>(`/api/runs/${encodeURIComponent(run)}/script/original`).then(
      (original) => {
        const originalText = original.scenes?.[value.index]?.text;
        if (originalText === undefined) setError("Pas de texte d'origine pour cette scène");
        else {
          setText(originalText);
          setNotice("Texte d'origine rétabli : enregistrez pour le garder.");
        }
      },
      (e: Error) => setError(e.message),
    );
  };
  const check = useLiveCheck(run, patch);
  const save = () =>
    api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(onSaved, (e: Error) => setError(e.message));
  return (
    <div className="editor">
      <label>
        Texte lu
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} />
      </label>
      <p className="small">
        <button className="small" disabled={disabled} onClick={restoreText}>
          Revenir au texte d'origine
        </button>
      </p>
      {value.shot ? (
        <>
          <label>
            Action (en anglais)
            <textarea value={action} onChange={(e) => setAction(e.target.value)} rows={2} />
          </label>
          <div className="row">
            <label>
              Caméra
              <select value={camera} onChange={(e) => setCamera(e.target.value)}>
                {Object.entries(CAMERAS).map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Lumière
              <input value={light} onChange={(e) => setLight(e.target.value)} />
            </label>
          </div>
          <fieldset className="row">
            <legend>Personnages présents</legend>
            {castIds.map((id) => (
              <label key={id}>
                <input
                  type="checkbox"
                  checked={characters.includes(id)}
                  onChange={() => setCharacters((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]))}
                />{" "}
                {id}
              </label>
            ))}
          </fieldset>
        </>
      ) : null}
      <label>
        Prompt de l'image clé (en anglais)
        <textarea value={imagePrompt} onChange={(e) => setImagePrompt(e.target.value)} rows={4} />
      </label>
      <label>
        Prompt du mouvement du clip (en anglais)
        <textarea value={motionPrompt} onChange={(e) => setMotionPrompt(e.target.value)} rows={3} />
      </label>
      <p className="small muted">
        Les personnages du plan restent envoyés comme références : un prompt personnalisé ne change pas leur visage. Modifier le
        prompt d'image redessine cette image et son clip ; le prompt de mouvement ne refait que le clip.
      </p>
      <p className="small">
        <button
          className="small"
          disabled={disabled}
          onClick={() => {
            setImagePrompt(value.image_prompt_default ?? "");
            setMotionPrompt(value.motion_prompt_default ?? "");
          }}
        >
          Revenir aux prompts générés
        </button>
      </p>
      <CheckResult check={check} />
      {notice ? <p className="small muted">{notice}</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <button className="primary" onClick={save} disabled={disabled || check?.valid === false}>
          Enregistrer
        </button>
        <button onClick={onCancel}>Annuler</button>
      </div>
    </div>
  );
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

export function LookEditor({ run, value, onSaved, onCancel, disabled }: EditorProps<CastView>) {
  const [look, setLook] = useState(value.look ?? "");
  const [error, setError] = useState<string | null>(null);
  const patch: ScriptPatch = { scenes: [], cast: [{ id: value.id, look }] };
  const save = () =>
    api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(onSaved, (e: Error) => setError(e.message));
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

export function PostEditor({
  run,
  value,
  onSaved,
  onCancel,
  disabled,
}: EditorProps<{ title: string; description: string; hashtags: string[] }>) {
  const [title, setTitle] = useState(value.title);
  const [description, setDescription] = useState(value.description);
  const [hashtags, setHashtags] = useState(value.hashtags.join(" "));
  const [error, setError] = useState<string | null>(null);
  const patch: ScriptPatch = {
    title,
    description,
    hashtags: hashtags.split(/[\s,]+/).filter(Boolean),
    scenes: [],
    cast: [],
  };
  const check = useLiveCheck(run, patch);
  const save = () =>
    api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch)).then(onSaved, (e: Error) => setError(e.message));
  return (
    <div className="editor">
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
      <CheckResult check={check} />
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
  children,
}: {
  url: string;
  disabled?: boolean;
  onDone: () => void;
  children: React.ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (file: File | undefined) => {
    if (!file || disabled) return;
    setError(null);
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
        Remplacer l'image…
      </button>
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
