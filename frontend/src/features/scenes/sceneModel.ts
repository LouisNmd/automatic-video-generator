import type { SceneView } from "../../api/client";
import { PARTS, partState } from "../../shared/board";

/** Worst state of the parts of a scene, for its thumbnail (the engine decides each part; this only picks one). */
const STATUS_ORDER = ["failed", "running", "stale", "to_validate", "ready", "locked", "validated"];
export function sceneStatus(scene: SceneView): string {
  const statuses = PARTS.map((part): string => partState(scene, part)?.status ?? "locked").filter(
    (status) => status !== "skipped",
  );
  return STATUS_ORDER.find((status) => statuses.includes(status)) ?? "validated";
}
/** A mark that goes with the words, so that the state is never given by colour alone. */
export const STATUS_SYMBOL: Record<string, string> = {
  failed: "!",
  running: "…",
  stale: "↻",
  to_validate: "●",
  ready: "○",
  locked: "–",
  validated: "✓",
};

export const PART_TONES: Record<string, "ok" | "attention" | "error"> = { validated: "ok", stale: "attention", failed: "error" };
