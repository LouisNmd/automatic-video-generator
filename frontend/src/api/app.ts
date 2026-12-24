import { api, json, type JobView, type Schemas } from "./client";

export const lastThemes = <T>() => api<T>("/api/themes");
export const suggestThemes = (body: object) => api<JobView>("/api/suggest", json("POST", body));
export const bugReport = <T = Schemas["BugReportView"]>(run: string | undefined, body: object) =>
  api<T>(run ? `/api/runs/${run}/bug-report` : "/api/bug-report", json("POST", body));

type Models = Schemas["ModelsView"];
/** The parallax models: their state, then the two orders of the download dialog. */
export const modelsState = () => api<Models>("/api/models");
export const downloadModels = () => api<Models>("/api/models/download", json("POST", {}));
export const cancelModels = () => api<Models>("/api/models/cancel", json("POST", {}));
