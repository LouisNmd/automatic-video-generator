import { useCallback, useEffect, useState } from "react";
import { type CastView, type ScenePrompt, type SceneView } from "../../api/client";
import { CopyButton } from "../../shared/copy";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { FrenchField } from "../../shared/FrenchField";
import { typed, useDraft, useUnsaved } from "../../shared/drafts";
import { Button } from "../../ui/Button";
import { Checkbox, Select, TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";
import { acceptImageText, rejectImageText, scenePrompt } from "../../api/images";

/** The framings a shot may have (the labels of the assembly moves are not among them). */
const SHOT_CAMERAS: Record<string, string> = {
  static: "plan fixe",
  slow_push_in: "lente avancée",
  slow_pull_out: "lent recul",
  slow_pan: "lent panoramique",
  crash_zoom: "zoom brusque (révélation)",
};

type ImageField = ScenePrompt["fields"] extends (infer F)[] | undefined ? F : never;

const FIELD_NAMES: Record<string, string> = {
  frame: "Description de l'image",
  image_prompt: "Prompt écrit de l'image",
  decor: "Décor",
  object: "Objet montré",
};

/** The change of the script that writes ``value`` in the field ``id``. */
const patchOf = (id: string, value: string): Record<string, unknown> =>
  id === "frame" ? { shot: { frame: value } } : { [id]: value };

/** One text sent to Gemini: in French when it was translated (the English folded), else in English. */
function ImageTextField({
  field,
  number,
  busy,
  draftKey,
  onSave,
  onFrench,
}: {
  field: ImageField;
  number: number;
  busy: boolean;
  draftKey: string;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
  /** Tells the block the French text now differs from the translation (null: it does not). */
  onFrench: (id: string, text: string | null) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const [french, setFrench] = useDraft(`${draftKey}:fr-${field.id}`, field.french ?? "");
  const name = `${FIELD_NAMES[field.id]} de la scène ${number}`;
  const changed = field.french && french !== field.french ? french : null;

  useEffect(() => onFrench(field.id, changed), [field.id, changed, onFrench]);

  const save = async () => {
    if (draft !== null && draft !== field.text) await onSave(patchOf(field.id, draft));
    setDraft(null);
  };
  useUnsaved(
    `${draftKey}:${field.id}`,
    draft !== null && draft !== field.text,
    async () => {
      await save();
      return true;
    },
    () => setDraft(null),
  );

  const english = (
    <TextArea
      aria-label={field.french ? `${name}, en anglais` : name}
      value={draft ?? field.text}
      disabled={busy}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => save()}
    />
  );
  if (!field.french) return <Field label={field.label}>{english}</Field>;
  return (
    <>
      <Field label={field.label}>
        <TextArea aria-label={name} value={french} disabled={busy} onChange={(e) => setFrench(e.target.value)} />
      </Field>
      <Disclosure title="Anglais envoyé à Gemini" summaryProps={{ "className": "small" }}>
        {english}
      </Disclosure>
    </>
  );
}

/** A proposal of new texts: before and after in French, the English folded. */
function ImageProposal({
  proposal,
  outdated,
  number,
  busy,
  onAccept,
  onReject,
}: {
  proposal: NonNullable<ScenePrompt["proposal"]>;
  outdated: boolean;
  number: number;
  busy: boolean;
  onAccept: () => void;
  onReject: () => void;
}) {
  return (
    <section className="card" aria-label={`Proposition pour l'image de la scène ${number}`}>
      {proposal.instructions ? <p className="small muted">Votre consigne : {proposal.instructions}</p> : null}
      {proposal.fields.map((f) => (
        <div key={f.id}>
          <p className="small">
            <strong>{f.label}</strong>
          </p>
          <p className="small muted prompt-text">Avant : {f.before_fr || f.before}</p>
          <p className="small prompt-text">Après : {f.after_fr || f.after}</p>
          <Disclosure title="En anglais" summaryProps={{ "className": "small" }}>
            <p className="small muted prompt-text">Avant : {f.before}</p>
            <p className="small prompt-text">Après : {f.after}</p>
          </Disclosure>
        </div>
      ))}
      {outdated ? <p className="small warn">Les textes ont changé depuis : redemandez la proposition.</p> : null}
      <div className="actions">
        {outdated ? null : (
          <Button variant="primary" size="small" disabled={busy} onClick={onAccept}>
            Accepter
          </Button>
        )}
        <Button size="small" disabled={busy} onClick={onReject}>
          Refuser
        </Button>
      </div>
    </section>
  );
}

/**
 * What the image of a scene is made of (#293, #391): the common style, the texts sent for its plan (read and
 * rewritten in French), and the whole prompt. The server lists and composes the texts; nothing is guessed here.
 */
export function ImagePlan({
  base,
  scene,
  busy,
  version,
  cast,
  onSave,
  draftKey,
  onAsk,
  onSaved,
}: {
  cast: CastView[];
  base: string;
  scene: SceneView;
  busy: boolean;
  version: string | undefined;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
  draftKey: string;
  /** Asks a paid action of Claude on the texts (rewrite or translation), after confirmation. */
  onAsk: (title: string, body: Record<string, unknown>) => void;
  onSaved: () => void;
}) {
  const number = scene.index + 1;
  const light = scene.shot?.light ?? "";
  const [lightDraft, setLightDraft] = useState<string | null>(null);
  const camera = scene.shot?.camera ?? "static";
  const characters = scene.shot?.characters ?? [];
  const [sent, setSent] = useState<ScenePrompt | null>(null);
  const [tick, setTick] = useState(0);
  const [hint, setHint] = useDraft(`${draftKey}:image-hint`, "");
  const [french, setFrench] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  

  useEffect(() => {
    let current = true;
    scenePrompt(base, scene.index).then(
      (p) => current && setSent(p),
      () => current && setSent(null),
    );
    return () => {
      current = false;
    };
  }, [base, scene.index, version, tick]);

  const onFrench = useCallback((id: string, text: string | null) => {
    setFrench((all) => {
      if ((all[id] ?? null) === text) return all;
      const next = { ...all };
      if (text === null) delete next[id];
      else next[id] = text;
      return next;
    });
  }, []);

  // Until the server has answered, the description of the script stands for the texts it will list.
  const written = scene.image_prompt;
  const fields: ImageField[] = sent?.fields?.length
    ? sent.fields
    : [
        written
          ? { id: "image_prompt", label: "Prompt de l'image écrit à la main", text: written }
          : { id: "frame", label: "Description de cette image", text: scene.shot?.frame ?? "" },
      ];
  const translated = fields.every((f) => f.french || !f.text.trim());
  const translate = () => onAsk("Traduire la description en anglais", { action: "from_french", french });
  useUnsaved(
    `${draftKey}:french`,
    Object.keys(french).length > 0,
    async () => {
      translate();
      return false;
    },
    () => fields.forEach((f) => typed.delete(`${draftKey}:fr-${f.id}`)),
  );

  const decide = async (method: "accept" | "reject") => {
    setError(null);
    setMessage(null);
    try {
      if (method === "accept") {
        await acceptImageText(base, scene.index);
        setMessage("Description enregistrée. L'image actuelle ne change pas tant que vous ne la redessinez pas.");
        onSaved();
      } else await rejectImageText(base, scene.index);
      fields.forEach((f) => typed.delete(`${draftKey}:fr-${f.id}`));
      setFrench({});
      setTick((n) => n + 1);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="image-plan">
      <section aria-label={`Style commun de la scène ${number}`}>
        <p className="small">
          <strong>Style commun (toutes les images)</strong> <a href="#/reglages">Modifier dans les réglages</a>
        </p>
        <p className="small muted prompt-text">{sent?.common ?? "–"}</p>
      </section>
      {sent?.plan_label ? <p className="small muted">Plan : {sent.plan_label}</p> : null}
      {fields.map((field) => (
        <ImageTextField
          key={`${scene.index}-${field.id}`}
          field={field}
          number={number}
          busy={busy}
          draftKey={draftKey}
          onSave={onSave}
          onFrench={onFrench}
        />
      ))}
      <div className="actions">
        {translated ? null : (
          <Button size="small" disabled={busy} onClick={() => onAsk("Voir en français", { action: "to_french" })}>
            Voir en français
          </Button>
        )}
        {Object.keys(french).length ? (
          <Button variant="primary" size="small" disabled={busy} onClick={translate}>
            Traduire
          </Button>
        ) : null}
      </div>
      <Field label="Consigne de réécriture" hint="Par exemple : « plus sombre, vu de profil, sans la bougie ».">
        <TextArea
          aria-label={`Consigne de réécriture de l'image de la scène ${number}`}
          maxLength={1000}
          value={hint}
          disabled={busy}
          onChange={(e) => setHint(e.target.value)}
        />
      </Field>
      <div className="actions">
        <Button size="small"
          disabled={busy || !hint.trim()}
          onClick={() => onAsk("Réécrire la description", { action: "rewrite", instructions: hint })}
        >
          Réécrire la description
        </Button>
      </div>
      {sent?.proposal ? (
        <ImageProposal
          proposal={sent.proposal}
          outdated={sent.proposal_outdated === true}
          number={number}
          busy={busy}
          onAccept={() => decide("accept")}
          onReject={() => decide("reject")}
        />
      ) : null}
      {message ? <p className="small" role="status">{message}</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      <p className="small">
        {sent?.sends_camera === false ? null : (
          <label>
            Cadrage et caméra{" "}
            <Select
              aria-label={`Cadrage de la scène ${number}`}
              value={camera}
              disabled={busy}
              onChange={(e) => onSave({ shot: { camera: e.target.value } })}
            >
              {Object.entries(SHOT_CAMERAS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </Select>
          </label>
        )}{" "}
        {sent?.sends_light === false ? null : (
          <label>
            Lumière{" "}
            <TextInput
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
        )}
      </p>
      {cast.length && sent?.sends_characters !== false ? (
        <p className="small" role="group" aria-label={`Personnages présents dans la scène ${number}`}>
          Personnages présents :{" "}
          {cast.map((member) => (
            <label key={member.id}>
              <Checkbox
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
      <ImageSource kind={scene.image_kind} dropped={!!sent?.dropped} />
      {scene.image_prompt ? (
        <p className="small warn">
          Le prompt de cette image est écrit à la main : c'est lui que vous modifiez ici. Le style commun reste ajouté.
        </p>
      ) : null}
      <section aria-label={`Prompt envoyé à Gemini pour la scène ${number}`}>
        <p className="small">
          <strong>Prompt envoyé à Gemini</strong> {sent?.prompt ? <CopyButton text={sent.prompt} /> : null}
        </p>
        {sent?.note ? <p className="small muted">{sent.note}</p> : null}
        <p className="small muted prompt-text">{sent?.prompt || "Indisponible"}</p>
      </section>
    </div>
  );
}

/** Why the texts would not change this image (#507); nothing for an image drawn by Gemini. The server says which. */
function ImageSource({ kind, dropped }: { kind?: string; dropped: boolean }) {
  if (kind === "manual" || (dropped && !["generated", "restored", "archive"].includes(kind ?? "")))
    return <p className="small warn">Image déposée à la main : elle reste prioritaire, les textes ne la changent pas.</p>;
  if (kind === "restored")
    return <p className="small warn">Version remise en place par vous : elle est gardée, les textes ne la changent pas.</p>;
  return kind === "archive" ? <p className="small muted">Image d'archive</p> : null;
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
  run,
  onTranslated,
}: {
  run: string;
  onTranslated: () => void;
  scene: SceneView;
  busy: boolean;
  /** The text typed and not yet saved (kept by the panel across scene changes). */
  draft: string;
  setDraft: (value: string) => void;
  proposal?: { scene: number; motion: string; motion_fr?: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  onSave: (patch: Record<string, unknown>) => Promise<void>;
}) {
  const number = scene.index + 1;
  const english = scene.shot?.motion ?? "";
  const french = scene.shot?.motion_fr;
  const saved = french ?? english;
  const [hint, setHint] = useState("");

  useEffect(() => {
    if (!proposal || proposal.scene !== scene.index || applied.has(proposal.seq)) return;
    applied.add(proposal.seq);
    setDraft(proposal.motion_fr || proposal.motion);
  }, [proposal, scene.index, setDraft]);

  // Claude's proposal left as it is already has its English: nothing to translate back.
  const written = (text: string) =>
    proposal?.scene === scene.index && text === proposal.motion_fr ? { motion: proposal.motion } : { motion_fr: text };

  return (
    <div className="image-plan">
      <FrenchField
        label="Ce qui se passe pendant la scène, de l'image de départ à la pose finale"
        ariaLabel={`Animation de la scène ${number}`}
        value={draft}
        disabled={busy}
        onChange={setDraft}
        english={english}
        french={french}
        run={run}
        fieldRef={`motion:${scene.index}`}
        onTranslated={onTranslated}
        service="pour l'animation"
      />
      {draft !== saved ? (
        <p className="small">
          <Button variant="primary" size="small" disabled={busy} onClick={() => onSave({ shot: written(draft) })}>
            Enregistrer l'animation
          </Button>{" "}
          <Button size="small" onClick={() => setDraft(saved)}>
            Annuler
          </Button>
        </p>
      ) : null}
      {draft.trim() ? null : (
        <p className="small muted">Pas de mouvement écrit : le clip garde l'ancien prompt à petits mouvements.</p>
      )}
      {onRewrite ? (
        <p className="small">
          <label>
            Consigne pour Claude (facultatif){" "}
            <TextInput maxLength={300} value={hint} onChange={(e) => setHint(e.target.value)} />
          </label>{" "}
          <Button size="small" disabled={busy} onClick={() => onRewrite(scene.index, hint)}>
            {saved.trim() ? "Réécrire l'animation avec Claude" : "Écrire l'animation avec Claude"}
          </Button>
        </p>
      ) : null}
    </div>
  );
}
