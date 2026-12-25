import { createPortal } from "react-dom";
import type { ReactNode } from "react";
import { Button } from "../../ui/Button";
import { RangeInput } from "../../ui/inputs";
import { ZONES, type Layer } from "./engine2dModel";
import { MarkBoard } from "./MarkBoard";
import { PlacingStage, type Placing } from "./PlacingStage";

interface Props {
  layers: Layer[];
  placing: Placing | null;
  onPlace: (placing: Placing | null) => void;
  busy: boolean;
  /** Where the image is placed on: the frame of the scene (#233); inline when absent. */
  marksHost: HTMLElement | null;
  fileUrl: (layer: Layer) => string | null;
  onMark: (layer: string, name: string, x: number, y: number, radius?: number) => Promise<void>;
  onRemove: (layer: string) => Promise<void>;
}

const protectedText = (count: number) =>
  count === 0 ? "Aucun personnage protégé" : `${count} personnage${count > 1 ? "s" : ""} protégé${count > 1 ? "s" : ""}`;

/** The protected zones placed on the image. The panel only says what is there; the
 * image itself is changed in the placing mode, never by a click made to look at it (#482). */
export function LayerMarks({
  layers: mine,
  placing,
  onPlace,
  busy,
  marksHost,
  fileUrl,
  onMark: mark,
  onRemove: remove,
}: Props) {
  const inFrame = (node: ReactNode) => (marksHost ? createPortal(node, marksHost) : node);
  const done = () => onPlace(null);
  const whole = mine.filter((l) => l.kind === "scene" && l.file);
  return (
    <>
      {whole.map((l) => {
        const free = ZONES.find((name) => !l.marks.some((m) => m.name === name));
        return (
          <div key={l.id} className="small" role="group" aria-label="Zones protégées">
            <p>
              {protectedText(l.marks.length)}{" "}
              <Button size="small" disabled={busy} aria-pressed={placing === "zones"} onClick={() => onPlace("zones")}>
                Protéger un personnage
              </Button>
            </p>
            {placing === "zones"
              ? inFrame(
                  <PlacingStage instruction="Cliquez sur chaque personnage. Rien ne bougera dans le cercle." onDone={done}>
                    <MarkBoard
                      layer={l}
                      url={fileUrl(l)}
                      onMove={(name, x, y) => mark(l.id, name, x, y)}
                      onAdd={(x, y) => free && !busy && void mark(l.id, free, x, y)}
                    />
                    {l.marks.map((m) => (
                      <label key={m.name}>
                        Taille de la zone : {m.label}{" "}
                        <RangeInput
                          min={0.03}
                          max={0.5}
                          step={0.01}
                          defaultValue={m.radius ?? 0.15}
                          disabled={busy}
                          onPointerUp={(e) => void mark(l.id, m.name, m.x, m.y, Number(e.currentTarget.value))}
                          onKeyUp={(e) => void mark(l.id, m.name, m.x, m.y, Number(e.currentTarget.value))}
                        />
                      </label>
                    ))}
                    {l.marks.length ? (
                      <Button size="small" disabled={busy} onClick={() => remove(l.id)}>
                        Retirer les zones protégées
                      </Button>
                    ) : null}
                  </PlacingStage>,
                )
              : null}
          </div>
        );
      })}
    </>
  );
}
