import { api, type JobView } from "./api/client";

/** Waits for a task of the worker to stop running and returns its final view. */
export async function finished(id: string): Promise<JobView> {
  for (;;) {
    const job = await api<JobView>(`/api/jobs/${id}`);
    if (job.status !== "running") return job;
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
}
