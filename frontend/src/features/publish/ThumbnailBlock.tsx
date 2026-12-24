import { useState } from "react";
import { api, json, mediaUrl, type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { useUnsaved } from "../../shared/drafts";
import { ModelsOffer } from "../../shared/ParallaxModels";
import { Button } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { Checkbox, TextInput } from "../../ui/inputs";

type Kit = components["schemas"]["PublishKit"];
type Cover = components["schemas"]["CoverView"];
type Result = components["schemas"]["CoverResult"];
type Style = "A" | "B" | "C";

const STYLES: [Style | null, string][] = [
  [null, "Automatique"],
  ["A", "Scène entière"],
  ["B", "Gros plan, titre en haut"],
  ["C", "Gros plan, titre en bas"],
];

const saved = (cover: Cover) => ({
  scene: cover.scene ?? null,
  style: cover.style ?? null,
  text: cover.text ?? null,
  strong_line: cover.strong_line ?? null,
  outline: cover.outline ?? true,
});

/** « Miniature » (#424): the server draws it; here the scene, the text, the style and the preview. */
export function ThumbnailBlock({
  run,
  cover,
  busy,
  onKit,
  onJob,
}: {
  run: string;
  cover: Cover;
  busy?: boolean;
  onKit: (kit: Kit) => void;
  onJob?: (job: JobView) => void;
}) {
  const current = saved(cover);
  const key = JSON.stringify(current);
  const [draft, setDraft] = useState(current);
  const [error, setError] = useState<string | null>(null);
  const dirty = JSON.stringify(draft) !== key;
  const proposed = cover.proposed_text ?? "";

  const make = async () => {
    setError(null);
    try {
      const result = await api<Result>(`/api/runs/${encodeURIComponent(run)}/cover`, json("PUT", draft));
      onKit(result.kit);
      if (result.job) onJob?.(result.job);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  useUnsaved("thumbnail", dirty, make, () => setDraft(saved(cover)));

  const chip = (selected: boolean, label: string, pick: () => void) => (
    <Button key={label} aria-pressed={selected} variant={selected ? "primary" : undefined} onClick={pick}>
      {label}
    </Button>
  );
  const lines = cover.lines ?? [];
  const picture = cover.exported ? mediaUrl(run, cover.exported) : null;
  return (
    <section>
      <h4>Miniature</h4>
      <div className="thumbnail-block">
        <div>
          {picture ? (
            <>
              <img className="thumbnail-preview" src={picture} alt="Miniature" />
              <p className="small muted">Vue grille du profil :</p>
              <div className="thumbnail-grid">
                <img src={picture} alt="Miniature dans la grille" />
              </div>
            </>
          ) : (
            <p className="small muted">Pas encore de miniature.</p>
          )}
        </div>
        <div className="thumbnail-settings">
          <div className="cover-list">
            {(cover.candidates ?? []).map((c) => (
              <Button
                key={c.scene}
                className={c.scene === draft.scene ? "cover-choice selected" : "cover-choice"}
                aria-pressed={c.scene === draft.scene}
                title={c.text}
                onClick={() => setDraft({ ...draft, scene: c.scene })}
              >
                {c.image ? <img src={mediaUrl(run, c.image)} alt={`Scène ${c.scene + 1}`} height={64} /> : null}
                <span className="small">{c.scene + 1}</span>
              </Button>
            ))}
          </div>
          <Field label="Texte de la miniature" hint="2 à 5 mots">
            <TextInput
              maxLength={40}
              value={draft.text ?? proposed}
              onChange={(e) => setDraft({ ...draft, text: e.target.value })}
            />
          </Field>
          {draft.text !== null && proposed ? (
            <Button onClick={() => setDraft({ ...draft, text: null })}>Reprendre le texte proposé</Button>
          ) : null}
          {draft.text === null && !proposed ? (
            <p className="small muted">Aucun texte choisi : proposez-en avec le bloc « Titre » plus bas, ou tapez-le.</p>
          ) : null}
          {cover.warning ? <p className="small muted">{cover.warning}</p> : null}
          {lines.length ? (
            <div className="actions">
              <span className="small">En jaune :</span>
              {lines.map((line, i) =>
                chip(
                  draft.strong_line === i || (draft.strong_line === null && i === lines.length - 1),
                  line,
                  () => setDraft({ ...draft, strong_line: i }),
                ),
              )}
              {chip(draft.strong_line === -1, "Aucune", () => setDraft({ ...draft, strong_line: -1 }))}
            </div>
          ) : null}
          <div className="actions">
            {STYLES.map(([style, label]) => chip(draft.style === style, label, () => setDraft({ ...draft, style })))}
          </div>
          <Checkbox
            label="Contour blanc"
            checked={draft.outline}
            onChange={(e) => setDraft({ ...draft, outline: e.target.checked })}
          />
          {cover.note ? <p className="small muted">{cover.note}</p> : null}
          {!cover.models_ready ? (
            <ModelsOffer
              offer={false}
              onReady={() => make()}
              text="Sans les outils de parallaxe, la miniature n'a que le titre, sans contour blanc."
            />
          ) : null}
          {cover.exported && !cover.up_to_date && !dirty ? (
            <p className="small muted">La miniature est à refaire : le dessin ou les choix ont changé.</p>
          ) : null}
          <div className="actions">
            <Button variant="primary" disabled={busy} onClick={() => make()}>
              {cover.exported ? "Mettre à jour" : "Créer la miniature"}
            </Button>
          </div>
          {error ? (
            <p className="error small" role="alert">
              {error}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}
