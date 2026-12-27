import { useState } from "react";
import { ApiError, type JobView, type SceneView, type Schemas } from "../../api/client";
import { useConfirm, useConfirmText, withConfirmation } from "../../shared/Confirm";
import { Field } from "../../ui/Field";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";
import { archiveQueries, chooseArchivePicture, removeArchivePicture, searchArchive } from "../../api/images";
import { getJob } from "../../api/jobs";

type Picture = Schemas["ArchivePicture"];

/** Waits before the second and third searches when Wikimedia does not say how long (#508). */
const DELAYS = [2, 5];
const LONGEST_WAIT = 10;

/** The same search on the site of Commons, or the pasted page itself. */
function onCommons(words: string): string {
  const text = words.trim();
  if (/^https?:/i.test(text)) return text;
  if (/^file:/i.test(text)) return `https://commons.wikimedia.org/wiki/${encodeURIComponent(text)}`;
  return `https://commons.wikimedia.org/w/index.php?title=Special:MediaSearch&type=image&search=${encodeURIComponent(text)}`;
}

interface Props {
  base: string;
  scene: SceneView;
  busy: boolean;
  /** The picture of this scene is not in the assembled video yet (#504). */
  notAssembled?: boolean;
  onChanged: () => void;
  /** Follows the paid task like any other one. */
  onJob: (job: JobView) => void;
}

/** A real picture from Wikimedia Commons for this scene (#305). Nothing is chosen without a click. */
export function ArchivePanel({ base, scene, busy, notAssembled, onChanged, onJob }: Props) {
  const confirm = useConfirm();
  const confirmText = useConfirmText();
  const [query, setQuery] = useState("");
  const [proposed, setProposed] = useState<string[]>([]);
  const [pictures, setPictures] = useState<Picture[] | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [overloaded, setOverloaded] = useState<{ words: string; message: string } | null>(null);

  const attempt = async (action: () => Promise<void>) => {
    setError(null);
    setOverloaded(null);
    setWorking(true);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRetrying(false);
      setWorking(false);
    }
  };
  const search = (words: string) =>
    attempt(async () => {
      setPictures(null);
      for (let tried = 0; ; tried += 1) {
        try {
          setPictures((await searchArchive(base, scene.index, words)).pictures);
          return;
        } catch (e) {
          if (!(e instanceof ApiError) || e.status !== 503) throw e;
          const asked = e.body.retry_after;
          const delay = typeof asked === "number" ? asked : DELAYS[tried];
          if (tried >= DELAYS.length || delay === undefined || delay > LONGEST_WAIT) {
            setOverloaded({ words, message: e.message });
            return;
          }
          setRetrying(true);
          await new Promise((resolve) => setTimeout(resolve, delay * 1000));
        }
      }
    });
  const propose = () =>
    attempt(async () => {
      let job = await withConfirmation(confirm, "Proposer des mots-clés", (confirmed) =>
        archiveQueries(base, scene.index, { confirmed }),
      );
      if (!job) return;
      onJob(job);
      while (job.status === "running") {
        await new Promise((resolve) => setTimeout(resolve, 500));
        job = await getJob(job.id);
      }
      const result = job.result as { queries?: string[] } | null;
      if (!result?.queries?.length) throw new Error(job.error?.message ?? "Aucun mot-clé proposé.");
      setProposed(result.queries);
    });
  const choose = (picture: Picture) =>
    attempt(async () => {
      await chooseArchivePicture(base, scene.index, picture.title_key);
      setPictures(null);
      onChanged();
    });
  const remove = () =>
    attempt(async () => {
      const sure = await confirmText(
        "Retirer l'image d'archive ?",
        "Elle reste dans les versions remplacées. La scène sera à redessiner (payant) ou à remplacer.",
        "Retirer",
      );
      if (!sure) return;
      await removeArchivePicture(base, scene.index);
      onChanged();
    });

  const disabled = busy || working;
  return (
    <Disclosure className="archive-panel" open={!!scene.archive} title="Image d'archive">
      {scene.archive ? (
        <>
          <p className="small">{scene.archive.credit_text}</p>
          {notAssembled ? <p className="small">Elle apparaîtra au prochain assemblage (gratuit).</p> : null}
          <div className="actions">
            <Button size="small" disabled={disabled} onClick={() => remove()}>
              Retirer l'archive
            </Button>
          </div>
        </>
      ) : null}
      <Field label="Mots à chercher sur Wikimedia Commons">
        <TextInput value={query} onChange={(e) => setQuery(e.target.value)} />
      </Field>
      <p className="small muted">Vous pouvez aussi coller l'adresse d'une page de Commons ou son nom (File:…).</p>
      <div className="actions">
        <Button size="small" disabled={disabled || !query.trim()} onClick={() => search(query)}>
          Chercher une archive
        </Button>
        <Button size="small" disabled={disabled} onClick={() => propose()}>
          Proposer des mots-clés (Claude)
        </Button>
      </div>
      {proposed.length ? (
        <div className="actions">
          {proposed.map((words) => (
            <Button
              key={words} size="small"
              disabled={disabled}
              onClick={() => {
                setQuery(words);
                return search(words);
              }}
            >
              {words}
            </Button>
          ))}
        </div>
      ) : null}
      {retrying ? <p className="small muted" role="status">Wikimedia est très demandé, nouvel essai…</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      {overloaded ? (
        <>
          <p className="error small">{overloaded.message}</p>
          <div className="actions">
            <Button size="small" disabled={disabled} onClick={() => search(overloaded.words)}>
              Réessayer
            </Button>
            <a className="small" href={onCommons(overloaded.words)} target="_blank" rel="noreferrer">
              La même recherche sur Commons
            </a>
          </div>
        </>
      ) : null}
      {pictures && pictures.length === 0 ? (
        <p className="small muted">Aucune image utilisable (licence, taille) : essayez d'autres mots.</p>
      ) : null}
      {pictures?.length ? (
        <>
          <p className="small muted">
            Vérifiez vous-même que personne de vivant ni d'enfant n'est reconnaissable : le filtre ne voit pas les images.
          </p>
          <ul className="archive-results">
            {pictures.map((picture) => (
              <li key={picture.page_url}>
                <img src={picture.thumbnail} alt={picture.title} loading="lazy" />
                <p className="small">
                  {picture.title}
                  <br />
                  {picture.author} · {picture.license} · {picture.width}×{picture.height}
                  <br />
                  <a href={picture.page_url} target="_blank" rel="noreferrer">
                    Page sur Commons
                  </a>
                </p>
                <Button variant="primary" size="small" disabled={disabled} onClick={() => choose(picture)}>
                  Utiliser cette image
                </Button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </Disclosure>
  );
}
