import { useState } from "react";
import type { Thing } from "../../api/diagram";
import { PlacingStage } from "./PlacingStage";

type Point = [number, number];

/** What is done on the image: show the boxes, or draw the box of ``name`` with two clicks, as for the beam. */
export interface Boxing {
  /** ``null`` only shows the boxes. */
  name: string | null;
}

interface Props {
  number: number;
  url: string;
  objects: Thing[];
  boxing: Boxing;
  onBox: (name: string, box: [number, number, number, number]) => void;
  onDone: () => void;
}

/** The objects of a drawing, each in its box; a box is drawn from its top left corner to its bottom right one. */
export function ObjectBoxes({ number, url, objects, boxing, onBox, onDone }: Props) {
  const [first, setFirst] = useState<Point | null>(null);
  const click = (event: React.MouseEvent<HTMLDivElement>) => {
    if (boxing.name === null) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const share = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000);
    const point: Point = [share((event.clientX - rect.left) / rect.width), share((event.clientY - rect.top) / rect.height)];
    if (!first) return setFirst(point);
    setFirst(null);
    // Two clicks in any order make the same box.
    onBox(boxing.name, [
      Math.min(first[0], point[0]),
      Math.min(first[1], point[1]),
      Math.max(first[0], point[0]),
      Math.max(first[1], point[1]),
    ]);
  };
  const instruction =
    boxing.name === null
      ? objects.length
        ? "Les objets repérés sur l'image."
        : "Aucun objet repéré sur cette image."
      : first
        ? `Cliquez le coin en bas à droite de « ${boxing.name} ».`
        : `Cliquez le coin en haut à gauche de « ${boxing.name} ».`;
  return (
    <PlacingStage instruction={instruction} onDone={onDone}>
      <div className="object-picture" data-testid="object-picture" data-drawing={boxing.name !== null} onClick={click}>
        <img src={url} alt={`Objets de la scène ${number}`} draggable={false} />
        {objects
          .filter((o) => o.name !== boxing.name)
          .map((o) => (
            <span
              key={o.name}
              className="object-box"
              style={{
                left: `${o.box[0] / 10}%`,
                top: `${o.box[1] / 10}%`,
                width: `${(o.box[2] - o.box[0]) / 10}%`,
                height: `${(o.box[3] - o.box[1]) / 10}%`,
              }}
            >
              <span>{o.name}</span>
            </span>
          ))}
        {first ? <span className="object-corner" style={{ left: `${first[0] / 10}%`, top: `${first[1] / 10}%` }} /> : null}
      </div>
    </PlacingStage>
  );
}
