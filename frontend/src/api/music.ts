import { api, json, type JobView, type MusicLibrary, type Schemas } from "./client";

export const listMusic = <T = Schemas["MusicView"][]>() => api<T>("/api/music");
export const musicLibrary = () => api<MusicLibrary>("/api/music/generated");
export const generateMusic = (body: object) => api<JobView>("/api/music/generated/generate", json("POST", body));
export const keepMusic = (sample: string, title: string) =>
  api<MusicLibrary>("/api/music/generated/keep", json("POST", { sample, title }));
export const removeMusic = (name: string) => api<MusicLibrary>("/api/music/generated/remove", json("POST", { name }));
/** The query makes the browser load a new sample again. */
export const musicSampleUrl = (name: string) => `/api/music/generated/samples/${encodeURIComponent(name)}?t=${Date.now()}`;
