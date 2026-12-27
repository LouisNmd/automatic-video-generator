import { mediaUrl, type SceneView } from "../../api/client";
import { PART_STATUS_TEXT } from "../../shared/board";
import { ImageLoading } from "../../shared/Loading";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { STATUS_SYMBOL, sceneStatus } from "./sceneModel";

interface Props {
  run: string;
  scene: SceneView;
  /** The size used by the contact sheet. */
  large: boolean;
  drawing: boolean;
  /** A drawing task runs and this scene, without an image, is not drawn yet. */
  waiting: boolean;
  alerts: number;
  current: boolean;
  onOpen: () => void;
}

/** One scene as a button: image, number, written state, symbol and alert mark. Opens the scene. */
export function FilmTile({ run, scene: s, large, drawing: isDrawing, waiting: isWaiting, alerts, current, onOpen }: Props) {
  const status = sceneStatus(s);
  const state = isDrawing ? "dessin en cours" : isWaiting ? "en attente de dessin" : (PART_STATUS_TEXT[status] ?? status);
  return (
    <Button
      className={`film film-${status}${large ? " film-large" : ""}${isWaiting ? " film-waiting" : ""}${current ? " film-current" : ""}`}
      aria-label={`Scène ${s.index + 1} : ${state}${alerts ? ", avec une alerte" : ""}${s.archive ? ", image d'archive" : ""}`}
      aria-current={current ? "true" : undefined}
      onClick={onOpen}
    >
      <span className="film-image">
        {isDrawing ? (
          <ImageLoading label="Dessin en cours" />
        ) : s.image ? (
          <img key={s.image.version} className="fade-in" src={mediaUrl(run, s.image)} alt="" loading="lazy" />
        ) : (
          <span className="film-empty" />
        )}
      </span>
      <span className="film-num">
        {s.index + 1}{" "}
        <span aria-hidden="true">
          {isDrawing ? "…" : isWaiting ? "◌" : (STATUS_SYMBOL[status] ?? "")}
          {alerts ? " ⚠" : ""}
        </span>
      </span>
      <span className="film-state">{state}</span>
      {s.archive ? <Badge>Archive</Badge> : null}
    </Button>
  );
}
