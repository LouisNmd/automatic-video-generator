import { api, json, type JobView } from "./client";
import { runBase } from "./runs";

const sceneUrl = (run: string, scene: number) => `${runBase(run)}/scenes/${scene}/engine2d`;
const layersUrl = (run: string) => `${runBase(run)}/layers`;

export const engine2dView = <T>(run: string, scene: number) => api<T>(sceneUrl(run, scene));
export const changeEngine2d = <T>(run: string, scene: number, body: object) => api<T>(sceneUrl(run, scene), json("PUT", body));
/** ``null`` goes back to the detected beam of light. */
export const setBeam = <T>(run: string, scene: number, placement: object | null) =>
  api<T>(`${sceneUrl(run, scene)}/beam`, placement ? json("PUT", placement) : { method: "DELETE" });
export const applyComposedImage = <T>(run: string, scene: number, body: object) =>
  api<T>(`${sceneUrl(run, scene)}/use-composed`, json("POST", body));

export const layerImageUrl = (run: string, layer: string) => `${layersUrl(run)}/image?layer=${encodeURIComponent(layer)}`;
export const placeMark = (run: string, mark: object) => api(`${layersUrl(run)}/marks`, json("PUT", mark));
export const recalculateMarks = (run: string, layer: string) =>
  api(`${layersUrl(run)}/marks/recalculate`, json("POST", { layer }));
export const keepLayer = <T>(run: string, layer: string) => api<T>(`${layersUrl(run)}/keep`, json("PUT", { layer }));
export const recheckLayers = <T>(run: string) => api<T>(`${layersUrl(run)}/recheck`, json("POST", {}));
export const layerRefusals = <T>(run: string) => api<T>(`${layersUrl(run)}/refusals`);
export const redrawLayers = (run: string, body: object) => api<JobView>(`${layersUrl(run)}/redraw`, json("POST", body));
export const drawLayers = (run: string, body: object) => api<JobView>(`${layersUrl(run)}/draw`, json("POST", body));
