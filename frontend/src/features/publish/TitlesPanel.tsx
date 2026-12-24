import { useEffect, useState } from "react";
import { api, ApiError, json, type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { useUnsaved } from "../../shared/drafts";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Field } from "../../ui/Field";
import { TextInput } from "../../ui/inputs";

type View = components["schemas"]["TitlesView"];
type Choice = components["schemas"]["TitleChoice"];

const dollars = (n: number) => `${n.toFixed(2).replace(".", ",")} $`;

function Length({ text, aimed }: { text: string; aimed: number }) {
  return (
    <span className="small muted">
      {text.length} caractères{text.length > aimed ? " : peut être coupé sur téléphone" : ""}
    </span>
  );
}

/** « Titre » (#425): the current title and thumbnail text, and pairs proposed on a paid click. */
export function TitlesPanel({
  run,
  revision,
  disabled,
  working,
  published,
  onJob,
  onSaved,
}: {
  run: string;
  /** Changes when the script or the running task does: the block is read again. */
  revision: string;
  disabled?: boolean;
  /** The reading or search started here is running. */
  working?: boolean;
  published: boolean;
  onJob: (job: JobView) => void;
  onSaved: () => void;
}) {
  const ask = useConfirm();
  const [view, setView] = useState<View | null>(null);
  const [draft, setDraft] = useState({ title: "", thumbnail: "" });
  const [error, setError] = useState<string | null>(null);
  const base = `/api/runs/${encodeURIComponent(run)}/titles`;

  const show = (next: View) => {
    setView(next);
    setDraft({ title: next.title ?? "", thumbnail: next.chosen?.thumbnail ?? "" });
  };
  useEffect(() => {
    api<View>(base).then(show, (e: Error) => setError(e.message));
  }, [base, revision]);

  const savedTitle = view?.title ?? "";
  const savedThumbnail = view?.chosen?.thumbnail ?? "";
  const dirty = view !== null && (draft.title !== savedTitle || draft.thumbnail !== savedThumbnail);

  const choose = async (choice: Choice) => {
    setError(null);
    try {
      show(await api<View>(`${base}/choice`, json("PUT", choice)));
      onSaved();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  const save = () =>
    choose({
      title: draft.title === savedTitle ? null : draft.title,
      thumbnail: draft.thumbnail === savedThumbnail ? null : draft.thumbnail,
    });
  useUnsaved("titles", dirty, save, () => setDraft({ title: savedTitle, thumbnail: savedThumbnail }));

  const search = async () => {
    setError(null);
    try {
      const job = await withConfirmation(ask, "Proposer des titres", (confirmed) =>
        api<JobView>(`${base}/search`, json("POST", { confirmed })),
      );
      if (job) onJob(job);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  if (!view) return error ? <p className="error small">{error}</p> : null;
  const finalists = view.finalists ?? [];
  const refused = view.refused ?? [];
  return (
    <div className="titles-panel">
      <h4>Titre</h4>
      <div className="editor">
        <Field label="Titre de la vidéo">
          <TextInput value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
        </Field>
        <Length text={draft.title} aimed={view.aimed_chars ?? 40} />
        <Field label="Texte de la miniature">
          <TextInput value={draft.thumbnail} onChange={(e) => setDraft({ ...draft, thumbnail: e.target.value })} />
        </Field>
        {published ? <p className="small muted">La vidéo est marquée publiée : le titre en ligne ne change pas.</p> : null}
        <div className="actions">
          {dirty ? (
            <Button variant="primary" disabled={disabled} onClick={() => save()}>
              Enregistrer
            </Button>
          ) : null}
          <Button busy={working} disabled={disabled} onClick={() => search()}>
            Proposer des titres
            {/* No price rather than a crash when the answer has none. */}
            {view.usd_low != null && view.usd_high != null
              ? ` (${dollars(view.usd_low)} à ${dollars(view.usd_high)})`
              : ""}
          </Button>
        </div>
      </div>
      {error ? (
        <p className="error small" role="alert">
          {error}
        </p>
      ) : null}
      {view.outdated ? <p className="small muted">Le texte a changé depuis cette recherche.</p> : null}
      {view.searched && finalists.length < 3 ? (
        <p className="small muted">
          {finalists.length
            ? `Propositions qui ont passé les deux juges : ${finalists.length} seulement.`
            : "Aucune proposition n'a passé les deux juges."}
        </p>
      ) : null}
      {finalists.map((pair) => (
        <div key={pair.id} className="title-pair">
          <p>
            <strong>{pair.title}</strong> <Length text={pair.title} aimed={view.aimed_chars ?? 40} />
          </p>
          <p className="small">
            Miniature : {pair.thumbnail} <span className="muted">({pair.angle})</span>
          </p>
          <div className="actions">
            <Button disabled={disabled} onClick={() => choose({ title: pair.title, thumbnail: pair.thumbnail })}>
              Choisir la paire
            </Button>
            <Button disabled={disabled} onClick={() => choose({ title: pair.title })}>
              Titre seul
            </Button>
            <Button disabled={disabled} onClick={() => choose({ thumbnail: pair.thumbnail })}>
              Miniature seule
            </Button>
          </div>
        </div>
      ))}
      {refused.length ? (
        <Disclosure title={`Titres écartés (${refused.length})`}>
          <ul>
            {refused.map((r, i) => (
              <li key={i} className="small">
                {r.title} / {r.thumbnail} : <span className="muted">{r.reason}</span>
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}
    </div>
  );
}
