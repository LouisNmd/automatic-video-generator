import { api, json, type JobView, type VoiceInfo } from "./client";

export const searchVoices = (params: URLSearchParams) => api<VoiceInfo[]>(`/api/voices?${params}`);
export const addVoice = (voice: { public_owner_id?: unknown; voice_id?: unknown }) =>
  api<{ voice_id: string }>("/api/voices/add", json("POST", { public_owner_id: voice.public_owner_id, voice_id: voice.voice_id }));
export const testVoice = (body: object) => api<JobView>("/api/voices/test", json("POST", body));
export const voiceSampleUrl = (name: string) => `/api/voices/samples/${encodeURIComponent(name)}?t=${Date.now()}`;
