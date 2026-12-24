import { useRef, useState } from "react";
import { nameOf, type Layer } from "./engine2dModel";

const STEP = 0.01;
const BIG_STEP = 0.05;
const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** Where the number of a mark goes around its point: another side for each neighbour already close to it (#270). */
const SIDES = ["right", "left", "below", "above"] as const;
const CLOSE = 0.1;

/** The words for the state of a mark: never a colour alone. */
function markState(m: Layer["marks"][number]): string {
  if (m.source === "click") return "placé à la main";
  if (!m.trusted) return `peu fiable (confiance ${Math.round(m.confidence * 100)} %) : à vérifier`;
  return "sûr";
}

/** A drawing with its marks: drag a point with the mouse, or select it and use the arrow keys. */
export function MarkBoard({
  layer,
  url,
  onMove,
  only,
  onAdd,
}: {
  layer: Layer;
  url: string | null;
  onMove: (name: string, x: number, y: number) => void;
  /** A click on the picture itself places something new there (the protected zones, #290). */
  onAdd?: (x: number, y: number) => void;
  /** Only this mark is shown (the one the app asks to click). */
  only?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [live, setLive] = useState<Record<string, [number, number]>>({});
  const at = (event: {
    clientX: number;
    clientY: number;
  }): [number, number] => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return [0.5, 0.5];
    return [
      clamp((event.clientX - rect.left) / rect.width),
      clamp((event.clientY - rect.top) / rect.height),
    ];
  };
  const marks = layer.marks.filter((m) => !only || m.name === only);
  const sides = marks.map((m, i) => {
    const near = marks.slice(0, i).filter((o) => Math.hypot(o.x - m.x, o.y - m.y) < CLOSE).length;
    return SIDES[near % SIDES.length];
  });
  return (
    <div className="mark-figure">
    <div
      ref={box}
      className="mark-board"
      data-testid={`marks-${layer.id}`}
      style={{
        position: "relative",
        display: "inline-block",
        touchAction: "none",
      }}
      onClick={(e) => {
        if (
          e.target !== e.currentTarget &&
          (e.target as HTMLElement).tagName !== "IMG"
        )
          return;
        const [x, y] = at(e);
        if (only) onMove(only, x, y);
        else onAdd?.(x, y);
      }}
      onPointerMove={(e) => drag && setLive((l) => ({ ...l, [drag]: at(e) }))}
      onPointerUp={(e) => {
        if (!drag) return;
        const [x, y] = at(e);
        setLive((l) => ({ ...l, [drag]: [x, y] }));
        onMove(drag, x, y);
        setDrag(null);
      }}
    >
      {url ? (
        <img
          src={url}
          alt={`Dessin ${nameOf(layer)}`}
          style={{ maxWidth: "min(100%, 270px)", display: "block" }}
          draggable={false}
        />
      ) : null}
      {marks.map((m) => {
        if (m.radius == null) return null;
        const [x, y] = live[m.name] ?? [m.x, m.y];
        return (
          <span
            key={`zone-${m.name}`}
            data-testid={`zone-${m.name}`}
            aria-hidden="true"
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: `${y * 100}%`,
              height: `${m.radius * 200}%`,
              aspectRatio: "1",
              transform: "translate(-50%, -50%)",
              borderRadius: "50%",
              border: "2px dashed currentColor",
              pointerEvents: "none",
            }}
          />
        );
      })}
      {marks.map((m, i) => {
        const [x, y] = live[m.name] ?? [m.x, m.y];
        return (
          <button
            type="button"
            key={m.name}
            className={`mark-dot${m.trusted ? "" : " mark-doubt"}${m.source === "click" ? " mark-hand" : ""}`}
            aria-label={`Repère ${m.label}${m.source === "click" ? " (à la main)" : ""}`}
            data-x={x}
            data-y={y}
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: `${y * 100}%`,
              transform: "translate(-50%, -50%)",
            }}
            onPointerDown={(e) => {
              e.stopPropagation();
              setDrag(m.name);
            }}
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => {
              const step = e.shiftKey ? BIG_STEP : STEP;
              const delta: Record<string, [number, number]> = {
                ArrowLeft: [-step, 0],
                ArrowRight: [step, 0],
                ArrowUp: [0, -step],
                ArrowDown: [0, step],
              };
              const d = delta[e.key];
              if (!d) return;
              e.preventDefault();
              const nx = clamp(Math.round((x + d[0]) * 1000) / 1000);
              const ny = clamp(Math.round((y + d[1]) * 1000) / 1000);
              setLive((l) => ({ ...l, [m.name]: [nx, ny] }));
              onMove(m.name, nx, ny);
            }}
          >
            <span aria-hidden="true" className={`mark-number mark-${sides[i]}`}>
              {i + 1}
            </span>
          </button>
        );
      })}
    </div>
      {marks.length ? (
        <ol className="mark-legend small" aria-label={`Légende des repères de ${nameOf(layer)}`}>
          {marks.map((m) => (
            <li key={m.name}>
              {m.label} : <span className="muted">{markState(m)}</span>
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}
