import { api, json, type JobView, type Schemas } from "./client";
import { runBase } from "./runs";

export type DiagramView = Schemas["DiagramView"];
export type DiagramScene = Schemas["DiagramScene"];
export type Sheet = DiagramScene["sheet"] & object;
export type Thing = Schemas["Thing"];
export type FigureView = Schemas["FigureView"];
export type FieldSpec = Schemas["FieldSpec"];

const base = (run: string) => `${runBase(run)}/diagram`;
export const getDiagram = (run: string) => api<DiagramView>(base(run));
export const prepareDiagram = (run: string, body: object) => api<JobView>(`${base(run)}/prepare`, json("POST", body));
export const saveSheet = (run: string, scene: number, sheet: Sheet) =>
  api<DiagramView>(`${base(run)}/${scene}`, json("PUT", sheet));
export const restoreSheet = (run: string, scene: number) =>
  api<DiagramView>(`${base(run)}/${scene}/proposed`, json("POST", {}));
export const saveObjects = (run: string, scene: number, objects: Thing[], previous: Thing[]) =>
  api<DiagramView>(`${base(run)}/${scene}/objects`, json("PUT", { objects, previous }));
