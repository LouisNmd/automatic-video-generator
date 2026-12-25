import type { RunDetail, SceneView, Schemas, StageState } from "../api/client";
import { typed as drafts } from "./drafts";

/* What the scene board and the page that follows the video both need to know about the scenes. */

export const PARTS = ["image", "animation", "montage"] as const;
export type Part = (typeof PARTS)[number];

export const PART_LABELS: Record<Part, string> = { image: "Image", animation: "Animation", montage: "Montage" };

/** Status of a part of a scene, in words (never by colour alone). */
export const PART_STATUS_TEXT: Record<string, string> = {
  locked: "verrouillée",
  ready: "à faire",
  running: "en cours",
  failed: "en échec",
  to_validate: "à valider",
  validated: "validée",
  stale: "à revalider",
  skipped: "non animée",
};

export const partState = (scene: SceneView, part: Part) => scene.states?.[part];
export const isDone = (scene: SceneView) =>
  PARTS.every((part) => ["validated", "skipped"].includes(partState(scene, part)?.status ?? ""));

const hasStates = (scene: SceneView) => PARTS.every((part) => partState(scene, part));

/** The board can be drawn for a run whose scenes carry their states (older runs only say why it is not there). */
export function hasBoard(detail: RunDetail): boolean {
  const scenes = detail.scenes ?? [];
  return scenes.length > 0 && scenes.every(hasStates);
}

/** True once something of a scene exists: the board then stays readable even if the characters are reopened (#372). */
export const anySceneMade = (scenes: SceneView[]) =>
  scenes.some((s) =>
    PARTS.some((part) => ["to_validate", "validated", "stale", "failed", "running"].includes(partState(s, part)?.status ?? "")),
  );

/**
 * The stages of the stepper, the same from the first day of a video to its publication (#372): the engine's two
 * image stages are always one « Scènes » step (« 5 / 9 scènes validées »). The engine decides every status.
 */
export function boardStages(stages: StageState[], scenes: SceneView[]): StageState[] {
  const keyframes = stages.find((s) => s.stage === "keyframes");
  const clips = stages.find((s) => s.stage === "clips");
  const states = scenes.flatMap((s) => PARTS.map((part) => partState(s, part)?.status ?? "locked"));
  const drawn = scenes.filter((s) => s.image).length;
  // Nothing is validated here (#481): the engine says whether the images are complete (« validated »), to complete
  // (« ready ») or outdated (« stale »).
  let status: StageState["status"] = keyframes?.status ?? "locked";
  if (status === "to_validate") status = "validated";
  if (clips?.status === "stale" && status === "validated") status = "stale";
  if (scenes.length === 0) status = "locked";
  if (states.includes("failed")) status = "failed";
  else if (states.includes("running")) status = "running";
  // Scenes without states (an old run): the engine's two stages say where it stands.
  const known = scenes.every(hasStates);
  if (!known) status = [keyframes, clips].find((s) => s && s.status !== "validated" && s.status !== "skipped")?.status ?? "validated";
  // A forced stage is validated whatever its scenes say (#352): the engine decided, the board repeats it.
  const global = [keyframes, clips].filter((s): s is StageState => !!s);
  const forced =
    status !== "running" &&
    global.some((s) => s.forced) &&
    global.every((s) => s.status === "validated" || s.status === "skipped");
  if (forced) status = "validated";
  const board = {
    ...(keyframes ?? clips),
    forced,
    stage: "scenes",
    label: "Scènes",
    status,
    detail: known && scenes.length > 0 && drawn < scenes.length ? `${drawn} / ${scenes.length} images` : "",
    stale_reason: forced ? null : (clips?.stale_reason ?? keyframes?.stale_reason ?? null),
  } as StageState;
  const out: StageState[] = [];
  for (const stage of stages) {
    if (stage.stage === "keyframes") out.push(board);
    else if (stage.stage === "clips") continue;
    else if (stage.stage === "assemble") out.push({ ...stage, label: "Assemblage" });
    else out.push(stage);
  }
  return out;
}

/** Typed but not yet saved values, kept outside the component so that leaving the stage does not lose them. */
/** The value of the text draft while the text is not being edited. */
export const NOT_EDITING = "\u0000";

/**
 * The typed and not yet saved drafts of the scenes of a run (spoken text, animation): they survive the panel, so the
 * page asks about them even when their scene is not shown (#311).
 */
export function sceneDrafts(run: string, scenes: SceneView[]) {
  return scenes.flatMap((scene) => {
    const key = `${run}:${scene.index}`;
    const fields = [
      { id: `${key}:text`, saved: scene.text, patch: (value: string) => ({ text: value }) },
      { id: `${key}:shot-motion`, saved: scene.shot?.motion_fr ?? scene.shot?.motion ?? "", patch: (value: string) => ({ shot: { motion_fr: value } }) },
    ];
    return fields.flatMap(({ id, saved, patch }) => {
      const entry = drafts.get(id);
      if (!entry || entry.value === saved || entry.value === NOT_EDITING) return [];
      return [{ patch: { index: scene.index, ...patch(entry.value) }, discard: () => void drafts.delete(id) }];
    });
  });
}

/** What Claude proposed for one scene: kept by the page until the person saves it. */
export interface PlanProposal {
  scene: number;
  shot: Schemas["Shot"];
  staging?: Schemas["Staging"] | null;
  /** The French of ``shot.frame`` and ``shot.motion``, written with the proposal (#466). */
  frame_fr?: string;
  motion_fr?: string;
  seq: number;
}
