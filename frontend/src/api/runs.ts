import { api, json, type ClipModelView, type JobView, type Plan, type RunDetail, type RunSummary, type StageResult } from "./client";

/** Address of a run; every route about one video starts with it. */
export const runBase = (run: string) => `/api/runs/${encodeURIComponent(run)}`;

export const listRuns = () => api<RunSummary[]>("/api/runs");
export const getRun = (run: string) => api<RunDetail>(runBase(run));
export const runEventsUrl = (run: string) => `${runBase(run)}/events`;
export const createRun = (form: object) => api<JobView>("/api/runs", json("POST", form));
/** « Terminer / Reprendre d'une traite » (#528): answers 409 with the quote until ``confirmed``. */
export const startAuto = (run: string, body: object) => api<JobView>(`${runBase(run)}/auto`, json("POST", body));

/** What running a stage would cost; ``model`` is the animation model, when one is chosen. */
export const stagePlan = (run: string, stage: string, model: string | null) =>
  api<Plan>(`${runBase(run)}/plan?stage=${encodeURIComponent(stage)}${model ? `&model=${encodeURIComponent(model)}` : ""}`);
/* Plan addresses are values here: a screen reads a price again only when its address changes. */
export const redrawImagePlanPath = (run: string, scene: number) =>
  `${runBase(run)}/plan?action=regenerate&step=visuals&scenes=${scene}`;
/** The clip of a scene: a new one, the first one, or nothing to pay when the scene is not animated. */
export const clipPlanPath = (run: string, scene: number, animated: boolean, hasClip: boolean, model: string | undefined) =>
  animated
    ? `${runBase(run)}/plan?action=${hasClip ? "regenerate&step=clips" : "animate"}&scenes=${scene}${model ? `&model=${encodeURIComponent(model)}` : ""}`
    : `${runBase(run)}/plan?action=none`;
export const readPlan = (path: string) => api<Plan>(path);
export const voiceAgainPlan = (run: string) => api<Plan>(`${runBase(run)}/plan?action=regenerate&step=voice`);

export const startRunJob = (run: string, body: object) => api<JobView>(`${runBase(run)}/jobs`, json("POST", body));
export const runStage = (run: string, stage: string, body: object) =>
  api<JobView>(`${runBase(run)}/stages/${stage}/run`, json("POST", body));
export const validateStage = (run: string, stage: string, body: object) =>
  api<StageResult>(`${runBase(run)}/stages/${stage}/validate`, json("POST", body));

export const listClipModels = () => api<ClipModelView[]>("/api/clips/models");
export const setDefaultClipModel = (model: string) => api("/api/clips/default-model", json("PUT", { model }));
export const setClipSelection = (run: string, scenes: number[] | null) =>
  api<Plan>(`${runBase(run)}/clips/selection`, json("PUT", { scenes }));

/** Opens the working folder in the Finder, or the folder of one video. */
export const openFolder = (run?: string) => api("/api/app/open", json("POST", run ? { run } : {}));
