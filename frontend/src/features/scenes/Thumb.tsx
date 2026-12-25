import { ImageLoading } from "../../shared/Loading";
import { nameOf } from "./engine2dModel";

/** A drawing's thumbnail; while the task draws it, the old image is dimmed with the pencil and a text (#272). */
export function Thumb({
  layer,
  url,
  making,
  waiting,
  width,
}: {
  layer: { id: string; name?: string };
  url: string | null;
  making: boolean;
  waiting: boolean;
  width: string;
}) {
  if (making) {
    return (
      <span className="thumb-making" aria-busy="true">
        <span className="thumb-stage" style={{ width }}>
          {url ? <img className="dimmed" src={url} alt={`Vignette de ${nameOf(layer)} (en cours de dessin)`} /> : null}
          <span className="thumb-pencil">
            <ImageLoading />
          </span>
        </span>
        <span className="small muted" role="status" aria-live="polite">
          Dessin en cours…
        </span>
      </span>
    );
  }
  if (!url)
    return (
      <span className="thumb-empty">
        {waiting ? "En attente" : "À dessiner"}
      </span>
    );
  return (
    <>
      <img src={url} alt={`Vignette de ${nameOf(layer)}`} style={{ maxWidth: width }} />
      {waiting ? <span className="small muted">En attente</span> : null}
    </>
  );
}
