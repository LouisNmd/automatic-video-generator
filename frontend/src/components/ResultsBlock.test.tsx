import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ResultsBlock } from "./ResultsBlock";

const entry = (extra: object = {}) => ({
  status: "ok",
  message: "",
  video_id: "abc",
  url: "",
  chosen: false,
  fetched_at: "2026-12-14T10:00:00+01:00",
  metrics: { views: 1200, likes: null },
  candidates: [],
  label: "YouTube Shorts",
  shown: ["views", "likes"],
  ...extra,
});
let results: Record<string, unknown>;
let calls: { url: string; method: string; body: unknown }[];

beforeEach(() => {
  calls = [];
  results = { run: "r", title: "", measured: ["youtube"], platforms: { youtube: entry() } };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify(results), { status: 200 });
  }) as typeof fetch;
});
afterEach(() => cleanup());

test("opening the page asks for one reading that keeps a fresh one, and shows a missing metric as unavailable", async () => {
  render(<ResultsBlock run="r" />);
  expect(await screen.findByText("1 200")).toBeTruthy();
  expect(screen.getByText("indisponible")).toBeTruthy();
  const refresh = calls.filter((c) => c.url.endsWith("/stats/refresh"));
  expect(refresh).toHaveLength(1);
  expect(refresh[0].body).toEqual({ force: false });
});

test("the button always reads again", async () => {
  render(<ResultsBlock run="r" />);
  await screen.findByText("1 200");
  await userEvent.click(screen.getByRole("button", { name: "Actualiser" }));
  await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/stats/refresh"))).toHaveLength(2));
  expect(calls.filter((c) => c.url.endsWith("/stats/refresh"))[1].body).toEqual({ force: true });
});

test("nothing is shown and nothing is read for a run that is not published on a measured platform", async () => {
  results = { run: "r", title: "", measured: [], platforms: {} };
  const { container } = render(<ResultsBlock run="r" />);
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(container.textContent).toBe("");
});

test("an expired YouTube authorisation shows the reconnect link, the rest is not blocked", async () => {
  results = {
    run: "r",
    title: "",
    measured: ["youtube"],
    platforms: { youtube: entry({ status: "expired", message: "L'autorisation YouTube a expiré (7 jours en mode test).", metrics: {} }) },
  };
  render(<ResultsBlock run="r" />);
  const link = (await screen.findByRole("link", { name: "Reconnecter YouTube" })) as HTMLAnchorElement;
  expect(link.getAttribute("href")).toBe("#/reglages");
});

test("an ambiguous case lists the videos and the click chooses one", async () => {
  results = {
    run: "r",
    title: "",
    measured: ["youtube"],
    platforms: {
      youtube: entry({
        status: "ambiguous",
        message: "Plusieurs vidéos récentes pourraient correspondre : cliquez sur la bonne.",
        metrics: {},
        candidates: [
          { id: "v1", title: "Premier", published_at: "2026-12-13T10:00:00Z", url: "" },
          { id: "v2", title: "Second", published_at: "2026-12-13T11:00:00Z", url: "" },
        ],
      }),
    },
  };
  render(<ResultsBlock run="r" />);
  await userEvent.click(await screen.findByRole("button", { name: "Second" }));
  await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.url.endsWith("/stats/youtube/video"))).toBe(true));
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ id: "v2" });
});

test("a missing metric shows its reason, and the live numbers are shown apart (#147)", async () => {
  results = {
    run: "r",
    title: "",
    measured: ["youtube"],
    platforms: {
      youtube: entry({
        metrics: { views: null, likes: null },
        missing: {
          views: "YouTube publie ces chiffres 48 à 72 h après la publication : disponibles vers le 15/12.",
          live_comments: "Les commentaires sont désactivés ou masqués sur cette vidéo.",
        },
        live: { views: 321, likes: 12, comments: null },
        live_fetched_at: "2026-12-14T10:05:00+01:00",
        retention_note: "YouTube ne publie pas ces chiffres.",
      }),
    },
  };
  render(<ResultsBlock run="r" />);
  expect(await screen.findByText(/disponibles vers le 15\/12/)).toBeTruthy();
  expect(screen.getByLabelText("Chiffres en direct")).toBeTruthy();
  expect(screen.getByText("321")).toBeTruthy();
  expect(screen.getByText(/En direct \(relevé à 10:05\)/)).toBeTruthy();
  expect(screen.getByText(/commentaires sont désactivés/)).toBeTruthy();
  expect(screen.getByText(/Courbe de rétention/)).toBeTruthy();
});

test("the estimated share who stayed is shown with its uncertainty and its help, only when it is computed", async () => {
  results = {
    run: "r",
    title: "",
    measured: ["youtube"],
    platforms: { youtube: entry({ metrics: { views: 188, engagedViews: 83 }, stayed_percent: 44.1, stayed_margin: 7 }) },
  };
  const { unmount } = render(<ResultsBlock run="r" />);
  expect(await screen.findByText(/Part restée après les premières secondes \(estimation\)/)).toBeTruthy();
  expect(screen.getByText(/44,1 % ± 7 points/)).toBeTruthy();
  expect(screen.getByText(/Les relectures en boucle comptent dans les vues/)).toBeTruthy();
  unmount();
  results = { run: "r", title: "", measured: ["youtube"], platforms: { youtube: entry() } };
  render(<ResultsBlock run="r" />);
  await screen.findByText("1 200");
  expect(screen.queryByText(/Part restée après les premières secondes/)).toBeNull();
});
