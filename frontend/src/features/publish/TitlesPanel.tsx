import { useEffect, useState } from "react";
import { ApiError, type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { useUnsaved } from "../../shared/drafts";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Field } from "../../ui/Field";
import { TextInput } from "../../ui/inputs";
import { chooseTitle, getTitles, searchTitles } from "../../api/publish";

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

/** The three ways to take a pair; a half that is missing has no button. */
function PairButtons({
  title,
  thumbnail,
  disabled,
  choose,
}: {
  title: string;
  thumbnail: string;
  disabled?: boolean;
  choose: (choice: Choice) => void;
}) {
  return (
    <div className="actions">
      {title && thumbnail ? (
        <Button disabled={disabled} onClick={() => choose({ title, thumbnail })}>
          Choisir la paire
        </Button>
      ) : null}
      {title ? (
        <Button disabled={disabled} onClick={() => choose({ title })}>
          Titre seul
        </Button>
      ) : null}
      {thumbnail ? (
        <Button disabled={disabled} onClick={() => choose({ thumbnail })}>
          Miniature seule
        </Button>
      ) : null}
    </div>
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
  

  const show = (next: View) => {
    setView(next);
    setDraft({ title: next.title ?? "", thumbnail: next.chosen?.thumbnail ?? "" });
  };
  useEffect(() => {
    getTitles<View>(run).then(show, (e: Error) => setError(e.message));
  }, [run, revision]);

  const savedTitle = view?.title ?? "";
  const savedThumbnail = view?.chosen?.thumbnail ?? "";
  const dirty = view !== null && (draft.title !== savedTitle || draft.thumbnail !== savedThumbnail);

  const choose = async (choice: Choice) => {
    setError(null);
    try {
      show(await chooseTitle<View>(run, choice));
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
        searchTitles<JobView>(run, { confirmed }),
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
          {pair.title ? (
            <p>
              <strong>{pair.title}</strong> <Length text={pair.title} aimed={view.aimed_chars ?? 40} />
            </p>
          ) : null}
          <p className="small">
            {pair.thumbnail ? `Miniature : ${pair.thumbnail} ` : ""}
            <span className="muted">({pair.angle})</span>
          </p>
          {pair.note ? <p className="small muted">À vérifier, {pair.note}</p> : null}
          <PairButtons title={pair.title} thumbnail={pair.thumbnail} disabled={disabled} choose={choose} />
        </div>
      ))}
      {refused.length ? (
        <Disclosure title={`Titres écartés (${refused.length})`}>
          <ul>
            {refused.map((r, i) => (
              <li key={i} className="small">
                {[r.title, r.thumbnail].filter(Boolean).join(" / ")} : <span className="muted">{r.reason}</span>
                <PairButtons title={r.title} thumbnail={r.thumbnail} disabled={disabled} choose={choose} />
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}
    </div>
  );
}
