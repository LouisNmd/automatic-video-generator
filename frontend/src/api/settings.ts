import { api, json, type AppInfo, type Check, type FoldersState, type KeychainState, type KeyState, type SettingsForm } from "./client";

export const appInfo = () => api<AppInfo>("/api/app");
export const settingsForm = <T = SettingsForm>() => api<T>("/api/settings/form");
export const settingsFolders = () => api<FoldersState>("/api/settings/folders");
export const saveSettings = (values: unknown) => api("/api/settings", json("PUT", { values }));
export const saveDefaultVoice = (voice: string) => api("/api/settings/voice", json("PUT", { voice_id: voice }));
export const enableArchive = () => api("/api/settings/archive", { method: "PUT" });
export const uploadMusic = (file: File) =>
  api("/api/settings/music", { method: "PUT", body: file, headers: { "Content-Type": file.type || "audio/mpeg" } });
export const pickFolder = (start: string | null) =>
  api<{ path: string | null }>("/api/app/pick-folder", json("POST", { start }));
export const setWorkdir = (path: string) => api<AppInfo>("/api/app/workdir", json("PUT", { path }));
export const pickWorkdir = () => api<{ path: string | null }>("/api/app/workdir/pick", { method: "POST" });
export const installChecks = () => api<Check[]>("/api/install");

export const listKeys = () => api<KeyState[]>("/api/keys");
export const saveKey = (name: string, value: string) => api<KeyState[]>(`/api/keys/${name}`, json("PUT", { value }));
export const removeKey = (name: string) => api<KeyState[]>(`/api/keys/${name}`, { method: "DELETE" });
export const keychainState = () => api<KeychainState>("/api/keychain");
export const unlockKeychain = () => api<KeychainState>("/api/keychain/unlock", json("POST", {}));
