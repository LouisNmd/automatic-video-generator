import { expect, test } from "vitest";
import type { SceneView, StageState } from "../../api/client";
import { anySceneMade, boardStages } from "../../shared/board";

// The stages never appear nor disappear during the life of a video (#372).
const NAMES = ["script", "factcheck", "hook", "voice", "cast", "keyframes", "clips", "assemble", "publish"];
const stages = (status: StageState["status"]) =>
  NAMES.map((stage) => ({ stage, label: stage, status }) as unknown as StageState);
const scene = (status: string) =>
  ({ states: { image: { status }, animation: { status }, montage: { status } } }) as unknown as SceneView;
const SHOWN = ["script", "factcheck", "hook", "voice", "cast", "scenes", "assemble", "publish"];

test.each([
  ["new video", "locked", []],
  ["voice to validate", "locked", [scene("locked")]],
  ["cast validated", "ready", [scene("ready")]],
  ["cast reopened", "locked", [scene("validated"), scene("to_validate")]],
  ["to revalidate", "stale", [scene("stale")]],
  ["all validated", "validated", [scene("validated")]],
] as const)("same stages, same numbers: %s", (_name, engine, scenes) => {
  const shown = boardStages(stages(engine), [...scenes]);
  expect(shown.map((s) => s.stage)).toEqual(SHOWN);
  expect(shown.map((s) => s.label).join()).not.toContain("keyframes");
});

test("no scene: locked, never validated, no « 0 / 0 »", () => {
  const board = boardStages(stages("validated"), []).find((s) => s.stage === "scenes")!;
  expect(board.status).toBe("locked");
  expect(board.detail).toBe("");
  expect(anySceneMade([scene("locked"), scene("ready")])).toBe(false);
  expect(anySceneMade([scene("to_validate")])).toBe(true);
});
