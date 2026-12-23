import { useState } from "react";
import { api, json, type JobView, type SceneView, type Schemas } from "../api/client";
import { useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import { Field } from "../ui/Field";

type Picture = Schemas["ArchivePicture"];

interface Props {
  base: string;
  scene: SceneView;
  busy: boolean;
  onChanged: () => void;
  /** Follows the paid task like any other one. */
  onJob: (job: JobView) => void;
}

/** A real picture from Wikimedia Commons for this scene (#305). Nothing is chosen without a click. */
export function ArchivePanel({ base, scene, busy, onChanged, onJob }: Props) {
  const confirm = useConfirm();
  const confirmText = useConfirmText();
  const [query, setQuery] = useState("");
  const [proposed, setProposed] = useState<string[]>([]);
  const [pictures, setPictures] = useState<Picture[] | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = `${base}/scenes/${scene.index}/archive`;

  const attempt = async (action: () => Promise<void>) => {
    setError(null);
    setWorking(true);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWorking(false);
    }
  };
  const search = (words: string) =>
    attempt(async () => {
      const found = await api<Schemas["ArchiveResults"]>(`${path}?query=${encodeURIComponent(words)}`);
      setPictures(found.pictures);
    });
  const propose = () =>
    attempt(async () => {
      let job = await withConfirmation(confirm, "Proposer des mots-clés", (confirmed) =>
        api<JobView>(`${path}/queries`, json("POST", { confirmed })),
      );
      if (!job) return;
      onJob(job);
      while (job.status === "running") {
        await new Promise((resolve) => setTimeout(resolve, 500));
        job = await api<JobView>(`/api/jobs/${job.id}`);
      }
      const result = job.result as { queries?: string[] } | null;
      if (!result?.queries?.length) throw new Error(job.error?.message ?? "Aucun mot-clé proposé.");
      setProposed(result.queries);
    });
  const choose = (picture: Picture) =>
    attempt(async () => {
      await api(path, json("PUT", { title: picture.title_key }));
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
      await api(path, { method: "DELETE" });
      onChanged();
    });

  const disabled = busy || working;
  return (
    <details className="archive-panel" open={!!scene.archive}>
      <summary>Image d'archive</summary>
      {scene.archive ? (
        <>
          <p className="small">{scene.archive.credit_text}</p>
          <div className="actions">
            <button type="button" className="small" disabled={disabled} onClick={() => void remove()}>
              Retirer l'archive
            </button>
          </div>
        </>
      ) : null}
      <Field label="Mots à chercher sur Wikimedia Commons">
        <input value={query} onChange={(e) => setQuery(e.target.value)} />
      </Field>
      <div className="actions">
        <button type="button" className="small" disabled={disabled || !query.trim()} onClick={() => void search(query)}>
          Chercher une archive
        </button>
        <button type="button" className="small" disabled={disabled} onClick={() => void propose()}>
          Proposer des mots-clés (Claude)
        </button>
      </div>
      {proposed.length ? (
        <div className="actions">
          {proposed.map((words) => (
            <button
              type="button"
              key={words}
              className="small"
              disabled={disabled}
              onClick={() => {
                setQuery(words);
                void search(words);
              }}
            >
              {words}
            </button>
          ))}
        </div>
      ) : null}
      {error ? <p className="error small">{error}</p> : null}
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
                <button type="button" className="small primary" disabled={disabled} onClick={() => void choose(picture)}>
                  Utiliser cette image
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </details>
  );
}
