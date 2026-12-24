import { api, json, type ImageRestored, type JobView, type ScenePrompt, type Schemas } from "./client";
import { runBase } from "./runs";

/** Address where a dropped file replaces the image of a character or of a scene. */
export const castImageUrl = (run: string, cast: string) => `${runBase(run)}/images/cast/${encodeURIComponent(cast)}`;
export const sceneImageUrl = (run: string, scene: number) => `${runBase(run)}/images/scene/${scene}`;
export const uploadImage = (url: string, file: File) =>
  api(url, { method: "PUT", body: file, headers: { "Content-Type": file.type || "application/octet-stream" } });
export const redrawCast = (run: string, cast: string, body: object) =>
  api<JobView>(`${castImageUrl(run, cast)}/redraw`, json("POST", body));
export const restoreImage = (run: string, kind: string, name: string, version: unknown) =>
  api<ImageRestored>(`${runBase(run)}/images/${kind}/${encodeURIComponent(name)}/restore`, json("POST", { version }));

/** The older versions of one image (``scope``) or of all of them. */
const historyUrl = (run: string, scope?: { kind: string; name: string }) =>
  scope
    ? `${runBase(run)}/images/${scope.kind}/${encodeURIComponent(scope.name)}/history`
    : `${runBase(run)}/images/history`;
export const imageHistory = <T>(run: string) => api<T>(historyUrl(run));
/** Without ``confirmed`` the server answers 409 with the sentence to show and deletes nothing. */
export const clearImageHistory = <T>(run: string, scope: { kind: string; name: string } | undefined, confirmed: boolean) =>
  api<T>(`${historyUrl(run, scope)}${confirmed ? "?confirmed=true" : ""}`, { method: "DELETE" });

/* The panels below receive the address of their run (``runBase``). */
const sceneUrl = (base: string, scene: number) => `${base}/scenes/${scene}`;
export const scenePrompt = (base: string, scene: number) => api<ScenePrompt>(`${sceneUrl(base, scene)}/prompt`);
export const changeImageText = (base: string, scene: number, body: object) =>
  api<JobView>(`${sceneUrl(base, scene)}/image-text`, json("POST", body));
export const acceptImageText = (base: string, scene: number) =>
  api(`${sceneUrl(base, scene)}/image-text/accept`, json("POST", {}));
export const rejectImageText = (base: string, scene: number) => api(`${sceneUrl(base, scene)}/image-text`, { method: "DELETE" });

const archiveUrl = (base: string, scene: number) => `${sceneUrl(base, scene)}/archive`;
export const searchArchive = (base: string, scene: number, query: string) =>
  api<Schemas["ArchiveResults"]>(`${archiveUrl(base, scene)}?query=${encodeURIComponent(query)}`);
export const archiveQueries = (base: string, scene: number, body: object) =>
  api<JobView>(`${archiveUrl(base, scene)}/queries`, json("POST", body));
export const chooseArchivePicture = (base: string, scene: number, title: unknown) =>
  api(archiveUrl(base, scene), json("PUT", { title }));
export const removeArchivePicture = (base: string, scene: number) => api(archiveUrl(base, scene), { method: "DELETE" });
