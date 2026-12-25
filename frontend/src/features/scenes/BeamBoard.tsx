import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { components } from "../../api/schema";
import { Slider } from "../../ui/Slider";
import { Button, LinkButton } from "../../ui/Button";
import { PlacingStage } from "./PlacingStage";

export type Beam = components["schemas"]["BeamView"];
export type Placement = components["schemas"]["BeamPlacement"];

const STATE: Record<Beam["source"], string> = {
  placed: "Faisceau placé à la main.",
  detected: "Faisceau détecté dans le dessin.",
  none: "Aucun faisceau trouvé.",
  unknown: "Le faisceau détecté sera montré après le prochain aperçu.",
};

/** Half width of a beam placed for the first time, as a share of the width of the drawing. */
const HALF = 0.05;

interface Props {
  number: number;
  url: string;
  beam: Beam;
  disabled: boolean;
  /** ``null`` goes back to the detection. */
  onSave: (placement: Placement | null) => void;
  /** The beam is being placed: the picture is shown, in the frame of the scene. */
  placing: boolean;
  onPlacing: (placing: boolean) => void;
  /** The frame of the scene; inline when absent. */
  host?: HTMLElement | null;
}

type Point = [number, number];

/** The beam of light (#401): the panel says which one is used; placing it by hand is done on the image, two clicks. */
export function BeamBoard({ number, url, beam, disabled, onSave, placing, onPlacing, host = null }: Props) {
  const [source, setSource] = useState<Point | null>(null);
  // The size of the drawing, so that the width of the beam is true on screen.
  const [size, setSize] = useState<Point>([1080, 1920]);
  const [w, h] = size;
  const shapes = beam.shapes ?? [];
  const placed = beam.source === "placed" ? shapes[0] : undefined;
  if (!placing && source) setSource(null);
  const click = (event: React.MouseEvent<HTMLDivElement>) => {
    if (disabled) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const share = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 10000) / 10000;
    const point: Point = [share((event.clientX - rect.left) / rect.width), share((event.clientY - rect.top) / rect.height)];
    if (!source) {
      setSource(point);
      return;
    }
    setSource(null);
    onSave({ x1: source[0], y1: source[1], x2: point[0], y2: point[1], half: placed?.half ?? HALF });
  };
  const inFrame = (node: ReactNode) => (host ? createPortal(node, host) : node);
  return (
    <div className="beam-board small">
      <h5>Faisceau de lumière</h5>
      <p className="beam-state">{STATE[beam.source]}</p>
      <div className="actions">
        <Button size="small" disabled={disabled} aria-pressed={placing} onClick={() => onPlacing(true)}>
          {placed ? "Replacer le faisceau" : "Placer le faisceau"}
        </Button>
        {placed ? (
          <LinkButton disabled={disabled} onClick={() => onSave(null)}>
            Revenir à la détection
          </LinkButton>
        ) : null}
      </div>
      {placing
        ? inFrame(
            <PlacingStage
              instruction={source ? "Cliquez maintenant là où la lumière arrive." : "Cliquez la source de la lumière sur l'image."}
              onDone={() => onPlacing(false)}
            >
              <div className="beam-picture" data-testid="beam-picture" onClick={click}>
                <img
                  src={url}
                  alt={`Faisceau de la scène ${number}`}
                  draggable={false}
                  onLoad={(e) => {
                    const { naturalWidth, naturalHeight } = e.currentTarget;
                    if (naturalWidth && naturalHeight) setSize([naturalWidth, naturalHeight]);
                  }}
                />
                <svg viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
                  {source ? <circle cx={source[0] * w} cy={source[1] * h} r={w * 0.02} /> : shapes.map((s, i) => <Outline key={i} shape={s} w={w} h={h} />)}
                </svg>
              </div>
              {placed ? (
                <Slider
                  label="Largeur du faisceau"
                  value={Math.round(placed.half * 200)}
                  min={2}
                  max={40}
                  step={1}
                  ticks={["Fin", "Moyen", "Large"]}
                  format={(v) => `${v} %`}
                  describe={(v) => `${v} % de la largeur de l'image`}
                  disabled={disabled}
                  onCommit={(v) => onSave({ ...placed, half: v / 200 })}
                />
              ) : null}
            </PlacingStage>,
          )
        : null}
    </div>
  );
}

/** The sides of a beam and an arrow along it, from its source to its arrival. */
function Outline({ shape, w, h }: { shape: Placement; w: number; h: number }) {
  const [ax, ay, bx, by] = [shape.x1 * w, shape.y1 * h, shape.x2 * w, shape.y2 * h];
  const length = Math.hypot(bx - ax, by - ay) || 1;
  const [ux, uy] = [(bx - ax) / length, (by - ay) / length];
  const half = shape.half * w;
  const head = w * 0.05;
  const corner = (x: number, y: number, side: number) => `${x - uy * half * side},${y + ux * half * side}`;
  return (
    <g>
      <polygon points={[corner(ax, ay, 1), corner(bx, by, 1), corner(bx, by, -1), corner(ax, ay, -1)].join(" ")} />
      <line x1={ax} y1={ay} x2={bx} y2={by} />
      <polyline
        points={[
          `${bx - ux * head - uy * head * 0.6},${by - uy * head + ux * head * 0.6}`,
          `${bx},${by}`,
          `${bx - ux * head + uy * head * 0.6},${by - uy * head - ux * head * 0.6}`,
        ].join(" ")}
      />
    </g>
  );
}
