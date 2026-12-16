import type { ClipModelView, ScriptSaved } from "../../api/client";

export const IMAGE_KINDS: Record<string, string> = {
  generated: "générée",
  manual: "déposée à la main",
  missing: "manquante",
};

export const CLIP_STATUS: Record<string, string> = {
  done: "clip prêt",
  manual: "clip déposé à la main",
  pending: "clip en cours chez le fournisseur",
  missing: "pas de clip",
};

export interface RunActionBody {
  action: "resume" | "regenerate" | "animate" | "assemble";
  step?: "script" | "factcheck" | "voice" | "visuals" | "captions" | "clips";
  scenes?: number[];
  accept_factcheck?: boolean;
  /** Animation model of the clips (``/api/clips/models``); the default one when absent. */
  model?: string;
}

/** Price of a model, in the French notation used everywhere else ("0,1413 $/s"). */
export function modelPrice(model: ClipModelView): string {
  return `${model.price_per_second.toFixed(4).replace(".", ",")} $/s`;
}

/** The animation model chosen in the panel, and the labels of the models that made the clips. */
export interface Animation {
  model: ClipModelView | undefined;
  label: (id: string) => string;
}

export interface SceneActions {
  busy: boolean;
  castIds: string[];
  run: (body: RunActionBody, title: string, warning?: string) => void;
  saved: (saved: ScriptSaved) => void;
  reload: () => void;
  /** Asked before replacing a key frame when its stage is validated (false cancels). */
  guard: () => Promise<boolean>;
  /** Opens the texts editor (script stage) for this scene. */
  editTexts: (scene: number) => void;
}

/** The "animate this scene" checkbox of a scene card. */
export interface SceneSelect {
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}

export const sceneWord = (n: number): string => `${n} scène${n > 1 ? "s" : ""}`;
