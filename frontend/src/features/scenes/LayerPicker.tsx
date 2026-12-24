import type { Layer } from "./engine2dModel";
import { nameOf } from "./engine2dModel";
import { Thumb } from "./Thumb";
import { Button } from "../../ui/Button";
import { Radio } from "../../ui/inputs";

interface Props {
  /** The scene (0-based): names the group of choices. */
  index: number;
  layers: Layer[];
  picked: Layer | undefined;
  onPick: (id: string) => void;
  busy: boolean;
  making: (id: string) => boolean;
  layerStatus: Record<string, string>;
  fileUrl: (layer: Layer) => string | null;
  onKeep: (layer: Layer) => void;
}

/** The drawings of the scene, one to be picked for a redraw; a refused one can be kept right here. */
export function LayerPicker({ index, layers: mine, picked: pickedLayer, onPick: setPick, busy, making, layerStatus, fileUrl, onKeep: keep }: Props) {
  return (
    <fieldset
      className="small pick-layer"
      aria-busy={mine.some((l) => making(l.id))}
    >
      <legend>Dessin à redessiner</legend>
      {mine.map((l) => (
        <div key={l.id} className="pick">
          <label>
            <Radio
              name={`pick-${index}`}
              checked={pickedLayer?.id === l.id}
              disabled={busy}
              onChange={() => setPick(l.id)}
            />{" "}
            <Thumb
              layer={l}
              url={fileUrl(l)}
              making={making(l.id)}
              waiting={layerStatus[l.id] === "waiting"}
              width="4rem"
            />{" "}
            {nameOf(l)}
          </label>
          {l.status === "refused" && l.file ? (
            <span className="small">
              {" "}
              {l.reasons.join(" ; ") || "refusé"}{" "}
              <Button size="small"
                disabled={busy}
                onClick={() => keep(l)}
              >
                Garder ce dessin quand même
              </Button>
            </span>
          ) : null}
        </div>
      ))}
    </fieldset>
  );
}
