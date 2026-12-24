import { api, json, type FactcheckFixed, type JobView, type Plan, type Schemas, type ScriptCheck, type ScriptPatch, type ScriptSaved } from "./client";
import { runBase } from "./runs";

export const saveScript = (run: string, patch: object) => api<ScriptSaved>(`${runBase(run)}/script`, json("PUT", patch));
export const checkScript = (run: string, patch: ScriptPatch) => api<ScriptCheck>(`${runBase(run)}/script/check`, json("POST", patch));
/** « Traduire en français » for a video made before (#466). */
export const translateFields = (run: string, fields: string[]) =>
  api<Record<string, boolean>>(`${runBase(run)}/script/french`, json("POST", { fields }));
export const originalScript = (run: string) => api<{ scenes?: { text?: string }[] }>(`${runBase(run)}/script/original`);
export const redrawPlan = (run: string, patch: ScriptPatch) => api<Plan>(`${runBase(run)}/script/redraw-plan`, json("POST", patch));
export const proofreadScript = (run: string, body: object) => api<JobView>(`${runBase(run)}/script/proofread`, json("POST", body));
export const rewriteScript = (run: string, body: object) => api<JobView>(`${runBase(run)}/script/rewrite`, json("POST", body));
export const reviewScript = (run: string, body: object) => api<JobView>(`${runBase(run)}/script/review`, json("POST", body));
export const acceptRewrite = (run: string, scene: number, silentVoice: boolean) =>
  api<ScriptSaved>(`${runBase(run)}/script/rewrite/accept`, json("POST", { scene, silent_voice: silentVoice }));
export const fixFactcheck = (run: string, scene: number, fix: object) =>
  api<FactcheckFixed>(`${runBase(run)}/scenes/${scene}/factcheck-fix`, json("PUT", fix));

const restructure = (run: string, path: string, init: RequestInit) =>
  api<Schemas["Restructured"]>(`${runBase(run)}/script/scenes${path}`, init);
/** ``confirmed`` is in the address: only call this once the person agreed. */
export const removeScene = (run: string, scene: number) => restructure(run, `/${scene}?confirmed=true`, { method: "DELETE" });
export const moveScene = (run: string, scene: number, direction: "up" | "down") =>
  restructure(run, `/${scene}/move`, json("POST", { direction }));
export const addScene = (run: string, index: number, beat: unknown) => restructure(run, "", json("POST", { index, beat }));
export const saveScenePlan = (run: string, scene: number, shot: unknown, staging: unknown, french: object = {}) =>
  restructure(run, `/${scene}/plan`, json("PUT", { shot, staging, ...french }));
export const writeScenePlan = (run: string, scene: number, body: object) =>
  api<JobView>(`${runBase(run)}/script/scenes/${scene}/plan`, json("POST", body));
