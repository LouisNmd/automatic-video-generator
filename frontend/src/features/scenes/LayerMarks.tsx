import { createPortal } from "react-dom";
import type { ReactNode } from "react";
import { Button } from "../../ui/Button";
import { RangeInput } from "../../ui/inputs";
import { ZONES, nameOf, type Layer } from "./engine2dModel";
import { MarkBoard } from "./MarkBoard";

interface Props {
  layers: Layer[];
  /** The mark the server asks to click, and its drawing. */
  next: [string, string, string] | undefined;
  nextLayer: Layer | undefined;
  /** « Vérifier les repères » is on. */
  checking: boolean;
  busy: boolean;
  /** Where the marks open large, in place of the image (#233); inline when absent. */
  marksHost: HTMLElement | null;
  fileUrl: (layer: Layer) => string | null;
  onMark: (layer: string, name: string, x: number, y: number, radius?: number) => Promise<void>;
  onRecalculate: (layer: string) => Promise<void>;
}

/** The points placed on the drawings: protected zones, the mark to click and the marks to check. */
export function LayerMarks({
  layers: mine,
  next,
  nextLayer,
  checking,
  busy,
  marksHost,
  fileUrl,
  onMark: mark,
  onRecalculate: recalc,
}: Props) {
  const inHost = (node: ReactNode) => (marksHost ? createPortal(node, marksHost) : node);
  return (
    <>
      {mine
        .filter((l) => l.kind === "scene" && l.file)
        .map((l) => {
          const free = ZONES.find(
            (name) => !l.marks.some((m) => m.name === name),
          );
          return (
            <div
              key={l.id}
              className="small"
              role="group"
              aria-label="Zones protégées"
            >
              <p>
                Protéger les personnages : cliquez sur chacun dans le
                dessin. Rien ne bouge à l'intérieur d'un cercle.
              </p>
              {inHost(
                <MarkBoard
                  layer={l}
                  url={fileUrl(l)}
                  onMove={(name, x, y) => mark(l.id, name, x, y)}
                  onAdd={(x, y) =>
                    free && !busy && void mark(l.id, free, x, y)
                  }
                />,
              )}
              {l.marks.map((m) => (
                <label key={m.name}>
                  Taille de la zone : {m.label}{" "}
                  <RangeInput
                    min={0.03}
                    max={0.5}
                    step={0.01}
                    defaultValue={m.radius ?? 0.15}
                    disabled={busy}
                    onPointerUp={(e) =>
                      void mark(
                        l.id,
                        m.name,
                        m.x,
                        m.y,
                        Number(e.currentTarget.value),
                      )
                    }
                    onKeyUp={(e) =>
                      void mark(
                        l.id,
                        m.name,
                        m.x,
                        m.y,
                        Number(e.currentTarget.value),
                      )
                    }
                  />
                </label>
              ))}
              {l.marks.length ? (
                <Button size="small"
                  disabled={busy}
                  onClick={() => recalc(l.id)}
                >
                  Retirer les zones protégées
                </Button>
              ) : null}
            </div>
          );
        })}
      {next && nextLayer ? (
        <div
          className="marks-ask"
          role="group"
          aria-label="Repère à vérifier"
        >
          <p className="small warn">
            {next[2].startsWith("Cliquez")
              ? next[2]
              : `Cliquez sur ${next[2]}`}
          </p>
          {inHost(
            <MarkBoard
              layer={nextLayer}
              url={fileUrl(nextLayer)}
              only={next[1]}
              onMove={(name, x, y) => mark(nextLayer.id, name, x, y)}
            />,
          )}
        </div>
      ) : null}
      {checking
        ? mine
            .filter((l) => l.kind !== "scene")
            .map((l) => (
              <div key={l.id} className="marks-check">
                <p className="small">
                  {nameOf(l)}{" "}
                  <Button size="small"
                    disabled={busy}
                    onClick={() => recalc(l.id)}
                  >
                    Recalculer les repères de {nameOf(l)}
                  </Button>
                </p>
                {inHost(
                  <MarkBoard
                    layer={l}
                    url={fileUrl(l)}
                    onMove={(name, x, y) => mark(l.id, name, x, y)}
                  />,
                )}
              </div>
            ))
        : null}
    </>
  );
}
