import { api, type JobView } from "./client";

export const getJob = (id: string) => api<JobView>(`/api/jobs/${id}`);
export const runJobs = (run: string) => api<JobView[]>(`/api/jobs?run=${encodeURIComponent(run)}`);
export const stopJob = (id: string) => api<JobView>(`/api/jobs/${id}/stop`, { method: "POST" });
/** Events of a task, from the ``start``-th one. */
export const jobEventsUrl = (id: string, start: number) => `/api/jobs/${id}/events?start=${start}`;
