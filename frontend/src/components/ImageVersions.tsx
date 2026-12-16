import { useState } from "react";
import { api, json, mediaUrl, type ImageRestored, type ImageVersion, type Media } from "../api/client";
import { formatDate } from "../format";
import { IMAGE_ORIGIN_LABELS } from "../labels";
import { HistoryClear } from "./HistoryClear";

interface Props {
  run: string;
  /** ``scene`` or ``cast``, and the scene index (0-based) or the character id. */
  kind: "scene" | "cast";
  name: string;
  /** What is shown now, and the versions it replaced (newest first). */
  current: Media | null | undefined;
  versions: ImageVersion[];
  /** Number of versions when the person asked for a redraw: a newer one means the old and new are compared. */
  comparedFrom: number | null;
  busy: boolean;
  onDone: () => void;
  onDismiss: () => void;
  onError: (message: string) => void;
}

const originOf = (kind: string) => IMAGE_ORIGIN_LABELS[kind] ?? kind;

/**
 * The older images of a place (#238): after a redraw the old and the new one side by side, then a row of versions.
 * Going back is free and asks one more click, never a payment confirmation. The server decides what is a version.
 */
export function ImageVersions({
  run,
  kind,
  name,
  current,
  versions,
  comparedFrom,
  busy,
  onDone,
  onDismiss,
  onError,
}: Props) {
  const [viewed, setViewed] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/api/runs/${encodeURIComponent(run)}/images/${kind}/${encodeURIComponent(name)}/restore`;

  const restore = async (version: ImageVersion) => {
    try {
      const result = await api<ImageRestored>(url, json("POST", { version: version.id }));
      setViewed(null);
      onDismiss();
      const scenes = result.redrawn_scenes ?? [];
      setNote(
        scenes.length > 0
          ? `Version reprise. Les scènes ${scenes.map((s) => s + 1).join(", ")} montrent ce personnage : elles seront à redessiner à la prochaine reprise (rien n'est payé maintenant).`
          : "Version reprise. Rien n'est payé, l'image ne sera pas redessinée.",
      );
      onDone();
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const comparing = comparedFrom !== null && versions.length > comparedFrom ? versions[0] : null;
  const shown = viewed ? versions.find((v) => v.id === viewed) : undefined;

  return (
    <div className="image-versions">
      {comparing ? (
        <div className="version-compare" role="group" aria-label="Ancienne et nouvelle image">
          <figure>
            <img src={mediaUrl(run, comparing.image)} alt="Ancienne image" />
            <figcaption className="small">Ancienne ({originOf(comparing.kind)})</figcaption>
          </figure>
          <figure>
            {current ? <img src={mediaUrl(run, current)} alt="Nouvelle image" /> : null}
            <figcaption className="small">Nouvelle</figcaption>
          </figure>
          <div className="actions">
            <button className="small" disabled={busy} onClick={onDismiss}>
              Garder la nouvelle
            </button>
            <button className="small" disabled={busy} onClick={() => void restore(comparing)}>
              Reprendre l'ancienne
            </button>
          </div>
        </div>
      ) : null}
      {versions.length > 0 ? (
        <details>
          <summary className="small">Versions ({versions.length})</summary>
          <ul className="version-row">
            {versions.map((v) => (
              <li key={v.id}>
                <button
                  className="version-thumb"
                  aria-pressed={viewed === v.id}
                  onClick={() => setViewed(viewed === v.id ? null : v.id)}
                  aria-label={`Version du ${formatDate(v.date)}, ${originOf(v.kind)}`}
                >
                  <img src={mediaUrl(run, v.image)} alt="" loading="lazy" />
                  <span className="small">{formatDate(v.date)}</span>
                  <span className="small muted">{originOf(v.kind)}</span>
                </button>
              </li>
            ))}
          </ul>
          {shown ? (
            <div className="version-large">
              <img src={mediaUrl(run, shown.image)} alt={`Version du ${formatDate(shown.date)}`} />
              <div className="actions">
                <button className="small" disabled={busy} onClick={() => void restore(shown)}>
                  Reprendre cette version
                </button>
                <button className="small" onClick={() => setViewed(null)}>
                  Fermer
                </button>
              </div>
            </div>
          ) : null}
          <HistoryClear
            run={run}
            scope={{ kind, name }}
            busy={busy}
            refresh={versions}
            onDone={onDone}
            onError={onError}
          />
        </details>
      ) : null}
      {note ? (
        <p className="small" role="status">
          {note}
        </p>
      ) : null}
    </div>
  );
}
