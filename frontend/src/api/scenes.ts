import { api, json, type AmbienceView, type JobView, type LayersSummary, type Schemas } from "./client";
import { runBase } from "./runs";

export const validateScene = (run: string, scene: number) =>
  api<{ next_scene?: number | null }>(`${runBase(run)}/scenes/${scene}/validate`, json("POST", {}));
export const validateScenePart = (run: string, scene: number, part: string, action: string) =>
  api(`${runBase(run)}/scenes/${scene}/${part}/${action}`, json("POST", {}));
export const rewriteMotion = (run: string, scene: number, body: object) =>
  api<JobView>(`${runBase(run)}/scenes/${scene}/motion`, json("POST", body));
export const setSceneClip = (run: string, scene: number, body: object) =>
  api<{ warnings?: string[] }>(`${runBase(run)}/clips/scenes/${scene}`, json("PUT", body));
export const previewScene = (run: string, scene: number) =>
  api<JobView>(`${runBase(run)}/scenes/${scene}/preview`, json("POST", {}));
export const layersSummary = (run: string) => api<LayersSummary>(`${runBase(run)}/layers/summary`);

export type Assembly = Schemas["AssemblyView"];
export const getAssembly = <T = Assembly>(run: string) => api<T>(`${runBase(run)}/assembly`);
export const saveAssembly = <T = Assembly>(run: string, body: object) => api<T>(`${runBase(run)}/assembly`, json("PUT", body));

export const getAmbience = (run: string) => api<AmbienceView>(`${runBase(run)}/ambience`);
export const generateMissingAmbience = (run: string, body: object) =>
  api<JobView>(`${runBase(run)}/ambience/generate-missing`, json("POST", body));
const sceneAmbience = (run: string, scene: number) => `${runBase(run)}/scenes/${scene}/ambience`;
export const setAmbienceText = (run: string, scene: number, text: string) =>
  api<AmbienceView>(sceneAmbience(run, scene), json("PUT", { text }));
export const setAmbienceEnabled = (run: string, scene: number, enabled: boolean) =>
  api<AmbienceView>(sceneAmbience(run, scene), json("PUT", { enabled }));
export const removeAmbience = (run: string, scene: number) => api<AmbienceView>(sceneAmbience(run, scene), { method: "DELETE" });
export const generateAmbience = (run: string, scene: number, again: boolean, body: object) =>
  api<JobView>(`${sceneAmbience(run, scene)}${again ? "/regenerate" : ""}`, json("POST", body));
