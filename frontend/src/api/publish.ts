import { api, json, type PublishKit, type Schemas } from "./client";
import { runBase } from "./runs";

type Done = Schemas["Done"];
export const publishKit = (run: string) => api<PublishKit>(`${runBase(run)}/publish`);
const publishedUrl = (run: string, platform: string) => `${runBase(run)}/published/${platform}`;
export const markPublished = (run: string, platform: string, url: string) =>
  api<PublishKit>(publishedUrl(run, platform), json("POST", { url }));
export const unmarkPublished = (run: string, platform: string) =>
  api<PublishKit>(publishedUrl(run, platform), { method: "DELETE" });
export const chooseSources = (run: string, wanted: boolean) =>
  api<PublishKit>(`${runBase(run)}/publish/sources`, json("PUT", { wanted }));
export const revealFile = <T = Done>(run: string, file: unknown) => api<T>(`${runBase(run)}/reveal`, json("POST", { file }));
export const copyToClipboard = <T = Done>(text: string) => api<T>("/api/clipboard", json("POST", { text }));
export const openUrl = <T = Done>(url: string, run: string) => api<T>("/api/open-url", json("POST", { url, run }));
export const saveCover = <T>(run: string, draft: object) => api<T>(`${runBase(run)}/cover`, json("PUT", draft));

const titlesUrl = (run: string) => `${runBase(run)}/titles`;
export const getTitles = <T>(run: string) => api<T>(titlesUrl(run));
export const chooseTitle = <T>(run: string, choice: object) => api<T>(`${titlesUrl(run)}/choice`, json("PUT", choice));
export const searchTitles = <T = never>(run: string, body: object) => api<T>(`${titlesUrl(run)}/search`, json("POST", body));
