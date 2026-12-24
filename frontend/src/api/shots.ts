import { api, json, type JobView, type Schemas } from "./client";
import { runBase } from "./runs";

type View = Schemas["ShotsView"];
const shotsUrl = (run: string) => `${runBase(run)}/shots`;

export const getShots = <T = View>(run: string) => api<T>(shotsUrl(run));
const change = <T>(run: string, path: string, body: object) => api<T>(`${shotsUrl(run)}${path}`, json("POST", body));
/** Accepts the proposals of these scenes (``scenes`` absent = all of them). */
export const acceptShots = <T = View>(run: string, body: { scenes?: number[] }) => change<T>(run, "/accept", body);
export const keepShot = <T = View>(run: string, scene: number) => change<T>(run, `/${scene}/keep`, {});
export const revertShot = <T = View>(run: string, scene: number) => change<T>(run, `/${scene}/revert`, {});
export const reviewShots = (run: string, body: object) => api<JobView>(`${shotsUrl(run)}/review`, json("POST", body));
