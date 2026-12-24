import { api, json, type UpdateProgress, type UpdateView } from "./client";

const post = (action: string) => api<UpdateView>(`/api/update/${action}`, json("POST", {}));
export const updateState = () => api<UpdateView>("/api/update");
export const updateProgress = () => api<UpdateProgress>("/api/update/progress");
export const updateStarted = () => api("/api/update/started", json("POST", {}));
export const checkUpdate = () => post("check");
export const downloadUpdate = () => post("download");
export const installUpdate = () => post("install");
export const cancelUpdate = () => post("cancel");
export const dismissUpdate = () => post("dismiss");
export const rollbackUpdate = () => post("rollback");
