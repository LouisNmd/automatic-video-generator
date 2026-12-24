import { useState } from "react";
import { api, json, type ScriptPatch, type ScriptSaved } from "../../api/client";
import { useUnsaved } from "../../shared/drafts";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";

/** Title, description and hashtags, corrected at « Publication » (#407): no stage is to validate again. */
export function PublishTexts({
  run,
  title,
  description,
  hashtags,
  published,
  disabled,
  onSaved,
}: {
  run: string;
  title: string;
  description: string;
  hashtags: string[];
  /** A platform is already marked as published: saving changes nothing online. */
  published: boolean;
  disabled?: boolean;
  onSaved: (result: ScriptSaved) => void;
}) {
  const [open, setOpen] = useState(false);
  const tags = hashtags.join(" ");
  const [draft, setDraft] = useState({ title, description, hashtags: tags });
  const [error, setError] = useState<string | null>(null);
  const dirty = draft.title !== title || draft.description !== description || draft.hashtags !== tags;
  const reset = () => setDraft({ title, description, hashtags: tags });

  const save = async () => {
    setError(null);
    const patch: ScriptPatch = {
      title: draft.title,
      description: draft.description,
      hashtags: draft.hashtags.split(/[\s,]+/).filter(Boolean),
      scenes: [],
      cast: [],
    };
    try {
      const result = await api<ScriptSaved>(`/api/runs/${encodeURIComponent(run)}/script`, json("PUT", patch));
      setOpen(false);
      onSaved(result);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  useUnsaved("publish-texts", dirty, save, reset);

  return (
    <Disclosure className="publish-texts" open={open} onToggle={(e) => setOpen(e.currentTarget.open)} title="Modifier les textes">
      <div className="editor">
        <Field label="Titre">
          <TextInput value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
        </Field>
        <Field label="Description">
          <TextArea value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
        </Field>
        <Field label="Hashtags" hint="Séparés par des espaces">
          <TextInput value={draft.hashtags} onChange={(e) => setDraft({ ...draft, hashtags: e.target.value })} />
        </Field>
        {published ? <p className="small muted">La publication déjà en ligne ne change pas.</p> : null}
        {error ? <p className="error small">{error}</p> : null}
        <div className="actions">
          <Button variant="primary" disabled={disabled || !dirty} onClick={() => save()}>
            Enregistrer
          </Button>
          <Button
            onClick={() => {
              reset();
              setOpen(false);
            }}
          >
            Annuler
          </Button>
        </div>
      </div>
    </Disclosure>
  );
}
