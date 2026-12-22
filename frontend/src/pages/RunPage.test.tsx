import { fireEvent, act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClipModelView, RunDetail } from "../api/client";
import { pageFromHash } from "../App";
import { RunPage } from "./RunPage";

const detail: RunDetail = {
  id: "20261208_roi",
  topic: "Le roi",
  max_scene_words: 18,
  max_hook_words: 12,
  brief: "",
  assembly_outdated: false,
  archive_enabled: false,
  created_at: "2026-12-08T10:00:00",
  title: "Le roi 👑",
  description: "d",
  hashtags: ["h"],
  steps: { voice: { status: "done", detail: "edge-tts, 6.0s" }, visuals: { status: "failed", error: "refusé" } },
  published: [],
  locked: false,
  own_duration: false,
  cost_usd: 0.52,
  version: "v1",
  duration: 6,
  target_duration: [35, 50],
  voice_engine: "edge-tts",
  voice: { path: "voice.mp3", version: "a" },
  final: null,
  caption: null,
  cast: [{ id: "roi", name: "le roi", real_person: false, look: "old king", image: null, image_kind: "missing", prompt: null }],
  scenes: [
    {
      index: 0,
      text: "Le roi mange.",
      beat: "hook",
      shot: { frame: "the king eats", motion: "", camera: "static", light: "firelight", characters: ["roi"] },
      claims: [],
      image: { path: "visuals/scene_00.png", version: "b" },
      image_kind: "manual",
      selected: true,
      animation_shown: true, preview_stale: false,
      prompt: "a prompt",
      image_prompt_default: "Generated image prompt.",
      motion_prompt_default: "Generated motion prompt.",
      start: 0,
      duration: 2,
      words: [
        { text: "Le", start: 0, end: 0.2 },
        { text: "roi", start: 0.3, end: 0.5 },
        { text: "mange.", start: 0.6, end: 1 },
      ],
      clip: { media: null, status: "pending", duration: null, requested: 4, task_id: "t1", provider: "wavespeed" },
    },
  ],
  factcheck: {
    checks: [
      {
        scene: 0,
        claim: "Le roi mangeait",
        verdict: "false",
        verdict_label: "FAUX",
        explanation: "Non",
        correction: "",
        sources: [{ title: "Archives", url: "https://example.org" }],
      },
    ],
    accepted_by_user: false,
    outdated: false,
    false_count: 1,
    doubtful_count: 0,
  },
  quality: [
    { stage: "keyframes", rule: "", message: "Images : refusé", level: "blocking", url: "" },
    { stage: "voice", rule: "", message: "Voix de secours edge-tts : ElevenLabs n'a pas été utilisé.", level: "watch", url: "" },
  ],
  missing: ["Vidéo finale pas encore assemblée"],
  problems: [],
};

const models: ClipModelView[] = [
  { id: "magi-2", label: "MAGI-2", provider: "wavespeed", min_duration: 4, max_duration: 15, price_per_second: 0.08, pricing_source: "s", pricing_date: "2026-12-08", key: "WAVESPEED_API_KEY", key_set: true, default: true },
  { id: "kling-v4.0", label: "Kling 4.0", provider: "wavespeed", min_duration: 3, max_duration: 30, price_per_second: 0.1413, pricing_source: "s", pricing_date: "2026-12-09", key: "WAVESPEED_API_KEY", key_set: false, default: false },
  { id: "wan-3.0", label: "Wan 3.0", provider: "wavespeed", min_duration: 2, max_duration: 30, price_per_second: 0.09, pricing_source: "s", pricing_date: "2026-12-07", key: "WAVESPEED_API_KEY", key_set: true, default: false },
];

let currentDetail: RunDetail = detail;
let currentModels: ClipModelView[] = models;

const planFor = (model: string | null) => {
  const usd = model === "wan-3.0" ? 0.3 : 0.5;
  return { action: "animate", items: [{ step: "clips", label: `Clips ${model}`, count: 1, usd_low: usd, usd_high: usd }], usd_low: usd, usd_high: usd, notes: [], paid: true };
};

beforeEach(() => {
  currentDetail = detail;
  currentModels = models;
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const target = new URL(String(url), "http://localhost");
    if (target.pathname.startsWith("/api/jobs")) return new Response("[]", { status: 200 });
    if (target.pathname === "/api/clips/models") return new Response(JSON.stringify(currentModels), { status: 200 });
    if (target.pathname.endsWith("/plan"))
      return new Response(JSON.stringify(planFor(target.searchParams.get("model"))), { status: 200 });
    if (target.pathname.endsWith("/script/original"))
      return new Response(JSON.stringify({ scenes: [{ text: "Texte d'origine." }] }), { status: 200 });
    if (init?.method === "PUT" && target.pathname.endsWith("/script"))
      return new Response(JSON.stringify({ check: { valid: true, problems: [], duration: null, error: null }, plan: planFor("magi-2") }), { status: 200 });
    if (init?.method === "POST")
      return new Response(
        JSON.stringify({
          detail: "Action payante",
          plan: { action: "regenerate voice", items: [{ step: "voice", label: "Voix : toute la prise (812 caractères)", count: 0, usd_low: 0.065, usd_high: 0.065 }], usd_low: 0.065, usd_high: 0.065, notes: [], paid: true },
        }),
        { status: 409 },
      );
    return new Response(JSON.stringify(currentDetail), { status: 200 });
  }) as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
  window.localStorage.clear();
});

test("the run page shows every part of the run, with states and problems in sight", async () => {
  render(<RunPage id="20261208_roi" />);
  expect(await screen.findByRole("heading", { name: "Le roi 👑" })).toBeTruthy();
  // A blocking item is written in the page; the others are one click away in the alerts button (#228).
  expect(screen.getByText("Images : refusé")).toBeTruthy();
  expect(screen.queryByText(/Voix de secours edge-tts/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /1 à regarder · 1 à corriger/ }));
  expect(screen.getByText(/Voix de secours edge-tts/)).toBeTruthy();
  expect(screen.getByText("FAUX")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Archives" })).toBeTruthy();
  expect(screen.getAllByText(/Accroche/).length).toBeGreaterThan(0);
  expect(screen.getByText("6 s").className).toBe("error"); // far below the 35-50 s target
  expect(screen.getByText(/hors cible/)).toBeTruthy();
  // The money already spent is written once in the page, in the header (#226).
  expect(screen.getAllByText(/Dépensé/)).toHaveLength(1);
  expect(screen.queryByText(/Coût de la vidéo/)).toBeNull();
});

test("clicking a scene plays it from its start and highlights the word heard", async () => {
  render(<RunPage id="20261208_roi" />);
  await screen.findByRole("heading", { name: "Le roi 👑" });
  // Looked up again each time: a reload of the run re-renders the player and detaches earlier elements.
  const words = () => screen.getByLabelText("Texte lu").querySelectorAll<HTMLElement>(".word");
  expect(words()).toHaveLength(3);
  // The click is repeated with the check: a reload of the run right after it would lose the position (flaky in CI).
  await waitFor(
    () => {
      fireEvent.click(words()[1]);
      expect(words()[1].className).toContain("word-active");
    },
    { timeout: 4000 },
  );
  expect(words()[0].className).toContain("word-past");
  expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled();
});

test("hash routes", () => {
  expect(pageFromHash("#/run/20261208_roi")).toEqual({ run: "20261208_roi" });
  expect(pageFromHash("#/couts")).toBe("costs");
  expect(pageFromHash("")).toBe("runs");
});

const scriptPut = () =>
  (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls
    .filter(([u, init]) => init?.method === "PUT" && String(u).endsWith("/script"))
    .map(([, init]) => JSON.parse((init as RequestInit).body as string))
    .at(-1);

test("the word count leaves out audio tags, and the mood (setting, palette) is saved with the texts", async () => {
  currentDetail = { ...detail, scenes: [{ ...(detail.scenes ?? [])[0], text: "Le roi [sighs] mange [laughs]." }] };
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  expect(await screen.findByText("Scène 1 · 3 mots")).toBeTruthy();

  await userEvent.type(screen.getByLabelText(/Époque et lieu/), "France, 1789");
  await userEvent.selectOptions(screen.getByLabelText("Palette"), "cold");
  await userEvent.selectOptions(screen.getByLabelText("Émotion visée"), "awe");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()?.setting).toBe("France, 1789"));
  expect(scriptPut().palette).toBe("cold");
  expect(scriptPut().emotion).toBe("awe");
});

test("an older script without an emotion is saved without touching it", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  expect((await screen.findByLabelText("Émotion visée")) as HTMLSelectElement).toHaveProperty("value", "");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()).toBeTruthy());
  expect(scriptPut()).not.toHaveProperty("emotion");
});

test("the text of one scene can be given back to the original script", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  await userEvent.click(await screen.findByRole("button", { name: "Revenir au texte d'origine" }));
  await waitFor(() => expect((screen.getByRole("textbox", { name: "Texte lu" }) as HTMLTextAreaElement).value).toBe("Texte d'origine."));
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()?.scenes[0].text).toBe("Texte d'origine."));
});

test("the texts editor holds no image nor animation field, and sends no shot nor prompt (#291)", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  await screen.findByRole("button", { name: "Enregistrer les textes" });
  expect(screen.queryByText("1. Image de départ")).toBeNull();
  expect(screen.queryByText("2. Animation")).toBeNull();
  expect(screen.queryByText(/zoom et un son/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()).toBeDefined());
  for (const field of ["shot", "image_prompt", "motion_prompt"]) expect(scriptPut().scenes[0]).not.toHaveProperty(field);
});

test("the angle asked with the topic is shown, only when there is one", async () => {
  currentDetail = { ...detail, brief: "Angle : le sandwich" };
  const first = render(<RunPage id="20261208_roi" />);
  expect(await screen.findByText("Angle : le sandwich")).toBeTruthy();
  expect(screen.getByText(/Angle demandé/)).toBeTruthy();
  first.unmount();
  currentDetail = { ...detail, brief: "" };
  render(<RunPage id="20261208_roi" />);
  await screen.findByRole("heading", { name: "Le roi 👑" });
  expect(screen.queryByText(/Angle demandé/)).toBeNull();
});
