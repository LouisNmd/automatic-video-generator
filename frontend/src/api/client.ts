import type { components } from "./schema";

export type Schemas = components["schemas"];
export type RunSummary = Schemas["RunSummary"];
export type StepSummary = Schemas["StepSummary"];
export type AppInfo = Schemas["AppInfo"];
export type KeyState = Schemas["KeyState"];
export type KeychainState = Schemas["KeychainState"];
export type Check = Schemas["Check"];
export type UpdateView = Schemas["UpdateView"];
export type UpdateProgress = Schemas["Progress"];
export type CostsReport = Schemas["CostsReport"];
export type RunDetail = Schemas["RunDetail"];
export type StageState = Schemas["StageState"];
export type StageResult = Schemas["StageResult"];
export type Plan = Schemas["Plan"];
export type LayersSummary = Schemas["LayersSummary"];
export type JobView = Schemas["JobView"];
export type AmbienceView = Schemas["AmbienceView"];
export type SceneAmbience = Schemas["SceneAmbience"];
export type JobEvent = Schemas["JobEvent"] & Record<string, unknown>;
export type ScriptPatch = Schemas["ScriptPatch"];
export type ScriptCheck = Schemas["ScriptCheck"];
export type ScriptSaved = Schemas["ScriptSaved"];
export type ScenePrompt = Schemas["ScenePrompt"];
export type FactcheckFixed = Schemas["FactcheckFixed"];
export type HookView = Schemas["HookView"];
export type HookFinalist = Schemas["Finalist"];
export type HookChoiceResult = Schemas["ChoiceResult"];
export type HookPreview = Schemas["Preview"];
export type CastView = Schemas["CastView"];
export type PublishKit = Schemas["PublishKit"];
export type PlatformKit = Schemas["PlatformKitView"];
export type VoiceInfo = Schemas["VoiceInfo"];
export type SettingsForm = Schemas["SettingsForm"];
export type SceneView = Schemas["SceneView"];
export type ClipModelView = Schemas["ClipModelView"];
export type Media = Schemas["Media"];
export type ImageVersion = Schemas["ImageVersion"];
export type ImageRestored = Schemas["ImageRestored"];
export type CostEntry = Schemas["CostEntry"];
export type MonthlyCosts = Schemas["MonthlyCosts"];
export type MusicLibrary = Schemas["MusicLibrary"];
export type GeneratedMusic = Schemas["GeneratedMusicView"];
export type FoldersState = Schemas["FoldersView"];
export type RunResults = Schemas["RunResults"];
export type PlatformResult = Schemas["PlatformResult"];
export type ResultsList = Schemas["ResultsList"];
export type BalancesView = Schemas["BalancesView"];
export type StatsConnections = Schemas["StatsConnections"];

/** Error raised for a non-2xx answer, with the server's French message. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly details: string[] = [],
    readonly body: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

function messageOf(detail: unknown, status: number): [string, string[]] {
  if (typeof detail === "string") return [detail, []];
  if (Array.isArray(detail)) {
    const lines = detail.map((d) => (typeof d === "string" ? d : JSON.stringify(d)));
    return [lines.join(" ; "), lines];
  }
  return [`Erreur ${status}`, []];
}

/** Calls the local API (same origin; the token travels in the HttpOnly cookie). */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (!response.ok) {
    let body: Record<string, unknown> = {};
    try {
      body = (await response.json()) as Record<string, unknown>;
    } catch {
      /* not JSON */
    }
    const [message, details] = messageOf(body.detail, response.status);
    throw new ApiError(response.status, message, details, body);
  }
  return (await response.json()) as T;
}

export const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/** URL of a file of a run (key frame, audio, video), served only from inside that run's folder. */
export const runFileUrl = (run: string, path: string, version?: string): string =>
  `/api/runs/${encodeURIComponent(run)}/files/${path.split("/").map(encodeURIComponent).join("/")}` +
  (version ? `?v=${encodeURIComponent(version)}` : "");

/** URL of a media described by the API (versioned: the browser reloads it only when the file changed). */
export const mediaUrl = (run: string, media: { path: string; version: string }): string =>
  runFileUrl(run, media.path, media.version);
