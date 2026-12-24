import { api, json, type HookChoiceResult, type HookPreview, type HookView, type JobView } from "./client";
import { runBase } from "./runs";

const hookUrl = (run: string) => `${runBase(run)}/hook`;

export const getHook = (run: string) => api<HookView>(hookUrl(run));
export const previewHook = (run: string, body: object) => api<HookPreview>(`${hookUrl(run)}/preview`, json("POST", body));
export const chooseHook = (run: string, body: object) => api<HookChoiceResult>(`${hookUrl(run)}/choice`, json("PUT", body));
export const reverifyHook = (run: string, body: object) => api<JobView>(`${hookUrl(run)}/reverify`, json("POST", body));
export const revertHook = (run: string) => api<HookView>(`${hookUrl(run)}/revert`, json("POST", {}));
