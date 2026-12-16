import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ResultsPage } from "./ResultsPage";
import { pageFromHash } from "../App";

const entry = (extra: object = {}) => ({
  status: "ok",
  message: "",
  video_id: "abc",
  url: "",
  chosen: false,
  fetched_at: "2026-12-14T10:00:00+01:00",
  metrics: { views: 1200, likes: 40, shares: 3, comments: 1 },
  candidates: [],
  label: "YouTube Shorts",
  shown: ["views", "likes", "shares", "comments"],
  ...extra,
});
const result = (run: string, title: string, platforms: Record<string, unknown>, extra: object = {}) => ({
  run,
  title,
  measured: Object.keys(platforms),
  platforms,
  scenes: [],
  reach: {},
  duration: 40,
  ...extra,
});

let runs: ReturnType<typeof result>[];
let calls: { url: string; method: string; body: unknown }[];
let failRefresh: { status: number; message: string } | null;
let afterRefresh: Record<string, ReturnType<typeof result>>;

beforeEach(() => {
  calls = [];
  failRefresh = null;
  afterRefresh = {};
  runs = [result("a", "Le roi", { youtube: entry() }), result("b", "Le pont", { youtube: entry({ metrics: { views: 7 }, shown: ["views"] }) })];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    const method = init?.method ?? "GET";
    calls.push({ url: path, method, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (path === "/api/stats/results")
      return new Response(JSON.stringify({ runs, comparisons: [], compared: [], min_videos: 5, unrecorded: 0 }));
    const match = /\/api\/runs\/([^/]+)\/stats/.exec(path);
    const run = match ? decodeURIComponent(match[1]) : "";
    if (path.endsWith("/stats/refresh") && failRefresh)
      return new Response(JSON.stringify({ detail: failRefresh.message }), { status: failRefresh.status });
    const found = afterRefresh[run] ?? runs.find((r) => r.run === run);
    return new Response(JSON.stringify(found));
  }) as typeof fetch;
});
afterEach(cleanup);

const refreshCalls = () => calls.filter((c) => c.url.endsWith("/stats/refresh"));

test("opening the page never refreshes: it shows one line per video with its main figures and the date", async () => {
  render(<ResultsPage />);
  const first = await screen.findByRole("region", { name: "Le roi" });
  expect(within(first).getByText(/Vues 1 200 · J'aime 40 · Partages 3/)).toBeTruthy();
  expect(within(first).getByText("Relevé le 14/12 à 10:00.")).toBeTruthy();
  expect(within(first).getByRole("link", { name: "Le roi" }).getAttribute("href")).toBe("#/run/a");
  expect(refreshCalls()).toHaveLength(0);
  expect(calls.every((c) => c.method === "GET")).toBe(true);
});

test("opening a line reads once, and shows the whole detail", async () => {
  afterRefresh = { a: result("a", "Le roi", { youtube: entry({ live: { views: 321 }, retention_note: "YouTube ne publie pas ces chiffres." }) }) };
  render(<ResultsPage />);
  await userEvent.click(await screen.findByRole("button", { name: "Ouvrir le détail de Le roi" }));
  expect(await screen.findByText(/Courbe de rétention/)).toBeTruthy();
  expect(screen.getByLabelText("Chiffres en direct")).toBeTruthy();
  expect(refreshCalls()).toHaveLength(1);
  expect(refreshCalls()[0].body).toEqual({ force: false });
  // closing and opening again does not ask the server again
  await userEvent.click(screen.getByRole("button", { name: "Fermer le détail de Le roi" }));
  await userEvent.click(screen.getByRole("button", { name: "Ouvrir le détail de Le roi" }));
  expect(refreshCalls()).toHaveLength(1);
});

test("« Actualiser » on a line always reads again, for that video only", async () => {
  render(<ResultsPage />);
  const second = await screen.findByRole("region", { name: "Le pont" });
  await userEvent.click(within(second).getByRole("button", { name: "Actualiser" }));
  await waitFor(() => expect(refreshCalls()).toHaveLength(1));
  expect(refreshCalls()[0].url).toContain("/runs/b/stats/refresh");
  expect(refreshCalls()[0].body).toEqual({ force: true });
});

test("an ambiguous video is marked on the line, choosing one then reads again", async () => {
  runs = [
    result("a", "Le roi", {
      youtube: entry({
        status: "ambiguous",
        message: "Plusieurs vidéos récentes pourraient correspondre : cliquez sur la bonne.",
        metrics: {},
        candidates: [
          { id: "v1", title: "Premier", published_at: "2026-12-13T10:00:00Z", url: "" },
          { id: "v2", title: "Second", published_at: "2026-12-13T11:00:00Z", url: "" },
        ],
      }),
    }),
  ];
  render(<ResultsPage />);
  expect(await screen.findByText(/Vidéo à choisir/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Ouvrir le détail de Le roi" }));
  await userEvent.click(await screen.findByRole("button", { name: "Second" }));
  await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.url.endsWith("/stats/youtube/video"))).toBe(true));
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ id: "v2" });
  await waitFor(() => expect(refreshCalls().some((c) => (c.body as { force: boolean }).force)).toBe(true));
});

test("an expired connection shows the link to the settings once, at the top", async () => {
  runs = [
    result("a", "Le roi", { youtube: entry({ status: "expired", message: "L'autorisation YouTube a expiré.", metrics: {} }) }),
    result("b", "Le pont", { youtube: entry({ status: "expired", message: "L'autorisation YouTube a expiré.", metrics: {} }) }),
  ];
  render(<ResultsPage />);
  await screen.findByRole("region", { name: "Le roi" });
  expect(screen.getAllByRole("link", { name: /Reconnecter YouTube/ })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Ouvrir le détail de Le roi" }));
  await screen.findByText(/L'autorisation YouTube a expiré\./, { selector: "p.warning" }).catch(() => undefined);
  expect(screen.getAllByRole("link", { name: /Reconnecter YouTube/ })).toHaveLength(1);
});

test("a video running a task answers 409: the message is shown on its line, nothing else breaks", async () => {
  failRefresh = { status: 409, message: "Une tâche est déjà en cours sur cette vidéo." };
  render(<ResultsPage />);
  const first = await screen.findByRole("region", { name: "Le roi" });
  await userEvent.click(within(first).getByRole("button", { name: "Actualiser" }));
  expect(await within(first).findByText(/Une tâche est déjà en cours/)).toBeTruthy();
  expect(within(screen.getByRole("region", { name: "Le pont" })).queryByText(/Une tâche/)).toBeNull();
});

test("« Tout actualiser » goes one video after the other and stops at the first error", async () => {
  failRefresh = { status: 429, message: "Quota atteint : réessayez demain." };
  render(<ResultsPage />);
  await userEvent.click(await screen.findByRole("button", { name: "Tout actualiser" }));
  expect(await screen.findByText(/Quota atteint/)).toBeTruthy();
  expect(refreshCalls()).toHaveLength(1);
});

test("« Tout actualiser » reads every video when all goes well", async () => {
  render(<ResultsPage />);
  await userEvent.click(await screen.findByRole("button", { name: "Tout actualiser" }));
  await waitFor(() => expect(refreshCalls()).toHaveLength(2));
  expect(refreshCalls().map((c) => c.body)).toEqual([{ force: true }, { force: true }]);
});

test("nothing published: a sentence says so, and TikTok is announced as not measured, with no empty box", async () => {
  runs = [];
  render(<ResultsPage />);
  expect(await screen.findByText(/Aucune vidéo publiée à mesurer/)).toBeTruthy();
  expect(screen.getByText(/TikTok n'est pas mesuré/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Tout actualiser" })).toBeNull();
});

test("the direct address opens that video's line and reads it once", async () => {
  expect(pageFromHash("#/resultats/a")).toEqual({ results: "a" });
  expect(pageFromHash("#/resultats")).toBe("results");
  render(<ResultsPage open="b" />);
  expect(await screen.findByRole("button", { name: "Fermer le détail de Le pont" })).toBeTruthy();
  await waitFor(() => expect(refreshCalls()).toHaveLength(1));
  expect(refreshCalls()[0].url).toContain("/runs/b/stats/refresh");
});
