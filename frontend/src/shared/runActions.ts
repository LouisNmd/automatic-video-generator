import type { ClipModelView } from "../api/client";

export const IMAGE_KINDS: Record<string, string> = {
  generated: "générée",
  manual: "déposée à la main",
  restored: "remise en place",
  archive: "image d'archive",
  missing: "manquante",
};

export interface RunActionBody {
  action: "resume" | "regenerate" | "animate" | "assemble";
  step?: "script" | "factcheck" | "voice" | "visuals" | "captions" | "clips";
  scenes?: number[];
  accept_factcheck?: boolean;
  /** Animation model of the clips (one of the catalogue); the default one when absent. */
  model?: string;
}

/** Price of a model, in the French notation used everywhere else ("0,1413 $/s"). */
export function modelPrice(model: ClipModelView): string {
  return `${model.price_per_second.toFixed(4).replace(".", ",")} $/s`;
}
