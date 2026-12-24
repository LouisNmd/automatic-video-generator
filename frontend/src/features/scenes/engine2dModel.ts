import type { components } from "../../api/schema";

export type RawView = components["schemas"]["Engine2DView"];
export type RawLayer = components["schemas"]["LayerView"];
export type Result = components["schemas"]["EngineResult"];
export type Kept = components["schemas"]["KeepResponse"];
export type Rechecked = components["schemas"]["RecheckResult"];
export type Report = components["schemas"]["RefusalReport"];
export type Layer = Required<RawLayer>;
export type View = Omit<Required<RawView>, "layers"> & { layers: Layer[] };

/** The server leaves out the lists that are empty: fill them so the screen reads them without checks. */
export function complete(raw: RawView): View {
  const layers = (raw.layers ?? []).map(
    (l) =>
      ({
        ...l,
        reasons: l.reasons ?? [],
        scenes: l.scenes ?? [],
        marks: l.marks ?? [],
        to_check: l.to_check ?? [],
      }) as Layer,
  );
  return {
    ...(raw as Required<RawView>),
    options: raw.options ?? [],
    effects: raw.effects ?? [],
    to_check: raw.to_check ?? [],
    layers,
  };
}

export const STATUS_TEXT: Record<string, string> = {
  accepted: "accepté",
  refused: "refusé",
  kept: "refusé par le contrôle, gardé par vous",
  manual: "déposé à la main",
  missing: "à dessiner",
};

/** What a drawing is called on screen: the server's French name, its identifier staying in the calls. */
export const nameOf = (layer: { id: string; name?: string }) => layer.name || layer.id;

/** « 2, 5 et 9 » (scene numbers, counted from 1). */
export function sceneList(indexes: number[]): string {
  const numbers = indexes.map((n) => n + 1);
  if (numbers.length < 2) return numbers.join("");
  return `${numbers.slice(0, -1).join(", ")} et ${numbers[numbers.length - 1]}`;
}

/** Zones of a whole picture, one per character (the server accepts no other name). */
export const ZONES = ["person_1", "person_2", "person_3", "person_4"];
