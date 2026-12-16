import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClipModelView, RunDetail } from "../api/client";
import { pageFromHash } from "../App";
import { ConfirmProvider } from "../components/Confirm";
import { RunPage } from "./RunPage";

const detail: RunDetail = {
  id: "20261208_roi",
  topic: "Le roi",
  max_scene_words: 18,
  max_hook_words: 12,
  brief: "",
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
      animation_shown: true,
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
  checklist: [{ id: "voice", label: "voice.mp3 → naturel", file: "voice.mp3", detail: null }],
  clips_estimate: null,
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
  expect(screen.getByText(/Voix de secours edge-tts/)).toBeTruthy();
  expect(screen.getByText("Images : refusé")).toBeTruthy();
  expect(screen.getByText("FAUX")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Archives" })).toBeTruthy();
  expect(screen.getByText("déposée à la main")).toBeTruthy();
  expect(screen.getByText("Pas encore dessiné")).toBeTruthy();
  expect(screen.getByText("clip en cours chez le fournisseur")).toBeTruthy();
  expect(screen.getAllByText(/Accroche/).length).toBeGreaterThan(0);
  expect(screen.getByText("6 s").className).toBe("error"); // far below the 35-50 s target
  expect(screen.getByText(/hors cible/)).toBeTruthy();
  // The money already spent is written once in the page, in the header (#226).
  expect(screen.getAllByText(/Dépensé/)).toHaveLength(1);
  expect(screen.queryByText(/Coût de la vidéo/)).toBeNull();
  const image = screen.getByAltText("Image clé de la scène 0");
  expect(image.getAttribute("src")).toBe("/api/runs/20261208_roi/files/visuals/scene_00.png?v=b");
});

test("clicking a scene plays it from its start and highlights the word heard", async () => {
  render(<RunPage id="20261208_roi" />);
  await screen.findByRole("heading", { name: "Le roi 👑" });
  // Looked up again each time: a reload of the run re-renders the player and detaches earlier elements.
  const words = () => screen.getByLabelText("Texte lu").querySelectorAll<HTMLElement>(".word");
  expect(words()).toHaveLength(3);
  await act(async () => {
    words()[1].click();
  });
  await waitFor(() => expect(words()[1].className).toContain("word-active"), { timeout: 4000 });
  expect(words()[0].className).toContain("word-past");
  expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled();
});

test("checklist ticks stay in the interface, not in the run", async () => {
  render(<RunPage id="20261208_roi" />);
  const box = await screen.findByRole("checkbox", { name: /voice.mp3/ });
  await userEvent.click(box);
  expect((box as HTMLInputElement).checked).toBe(true);
  expect(JSON.parse(window.localStorage.getItem("checklist:20261208_roi") ?? "{}")).toEqual({ voice: true });
  expect((globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.every(([, init]) => !init?.method)).toBe(true);
});

test("hash routes", () => {
  expect(pageFromHash("#/run/20261208_roi")).toEqual({ run: "20261208_roi" });
  expect(pageFromHash("#/couts")).toBe("costs");
  expect(pageFromHash("")).toBe("runs");
});

test("redoing the voice warns that the whole take is redone, with its cost", async () => {
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Refaire la voix" }));
  const dialog = await screen.findByRole("dialog", { name: "Refaire la voix" });
  expect(dialog.textContent).toContain("c'est toute la voix qui sera refaite");
  expect(dialog.textContent).toContain("812 caractères");
});

test("\"Aucune\" keeps the scene whose clip is running selected, and starts nothing paid", async () => {
  render(<RunPage id="20261208_roi" />);
  const none = await screen.findByRole("button", { name: "Aucune" });
  await userEvent.click(none);
  await waitFor(() => {
    const calls = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls;
    const put = calls.find(([, init]) => init?.method === "PUT");
    expect(put?.[0]).toBe("/api/runs/20261208_roi/clips/selection");
    expect(JSON.parse((put?.[1] as RequestInit).body as string)).toEqual({ scenes: [0] });
  });
  expect((globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.some(([url]) => String(url).endsWith("/jobs"))).toBe(false);
});

test("the animation model: keyless models are disabled, the default is selected, and the cost follows the choice", async () => {
  render(<RunPage id="20261208_roi" />);
  const select = (await screen.findByLabelText(/Modèle d'animation/)) as HTMLSelectElement;
  expect(select.value).toBe("magi-2");
  const kling = within(select).getByRole("option", { name: /Kling 4.0/ }) as HTMLOptionElement;
  expect(kling.disabled).toBe(true);
  expect(kling.textContent).toContain("clé manquante");
  expect(await screen.findByText(/Sélection avec MAGI-2 : ≈ 0,50 \$/)).toBeTruthy();

  await userEvent.selectOptions(select, "wan-3.0");
  expect(await screen.findByText(/Sélection avec Wan 3.0 : ≈ 0,30 \$/)).toBeTruthy();
  const planCalls = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.map(([u]) => String(u));
  expect(planCalls.some((u) => u.includes("/plan?action=animate&model=wan-3.0"))).toBe(true);
});

test("animating sends the chosen model; a missing key blocks it with a way to add it", async () => {
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.selectOptions(await screen.findByLabelText(/Modèle d'animation/), "wan-3.0");
  await userEvent.click(await screen.findByRole("button", { name: "Animer 1 scène" }));
  await waitFor(() => {
    const post = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse((post?.[1] as RequestInit).body as string)).toMatchObject({ action: "animate", model: "wan-3.0", confirmed: false });
  });

  cleanup();
  currentModels = models.map((m) => (m.default ? { ...m, key_set: false } : m));
  render(<RunPage id="20261208_roi" />);
  expect(await screen.findByText(/Clé WAVESPEED_API_KEY manquante pour MAGI-2/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "ajoutez-la dans Réglages > Clés" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Animer 1 scène" }) as HTMLButtonElement).disabled).toBe(true);
});

test("a clip made with another model shows it, is kept, and can be redone with the picked model on request", async () => {
  currentDetail = {
    ...detail,
    scenes: [{ ...(detail.scenes ?? [])[0], clip: { media: { path: "clips/scene_00.mp4", version: "c" }, status: "done", duration: 4, requested: 4, task_id: null, provider: null, model: "magi-2" } }],
  };
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  expect(await screen.findByText(/fait avec MAGI-2/)).toBeTruthy();
  expect(screen.queryByText(/déjà animée avec/)).toBeNull(); // same model as the default: nothing to say

  await userEvent.selectOptions(await screen.findByLabelText(/Modèle d'animation/), "wan-3.0");
  expect(await screen.findByText(/déjà animée avec MAGI-2, conservée/)).toBeTruthy();
  await userEvent.click(await screen.findByRole("button", { name: "Refaire avec Wan 3.0" }));
  await waitFor(() => {
    const post = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse((post?.[1] as RequestInit).body as string)).toMatchObject({
      action: "regenerate",
      step: "clips",
      scenes: [0],
      model: "wan-3.0",
    });
  });
});

test("the picked model can become the default, which writes clips.model in the settings", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.selectOptions(await screen.findByLabelText(/Modèle d'animation/), "wan-3.0");
  await userEvent.click(await screen.findByRole("button", { name: "Utiliser ce modèle par défaut" }));
  await waitFor(() => {
    const put = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.find(([u, init]) => init?.method === "PUT" && String(u) === "/api/clips/default-model");
    expect(JSON.parse((put?.[1] as RequestInit).body as string)).toEqual({ model: "wan-3.0" });
  });
});

const scriptPut = () =>
  (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls
    .filter(([u, init]) => init?.method === "PUT" && String(u).endsWith("/script"))
    .map(([, init]) => JSON.parse((init as RequestInit).body as string))
    .at(-1);

test("the texts are edited together: a prompt is sent only when changed", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  const image = (await screen.findByLabelText(/Prompt de l'image clé/)) as HTMLTextAreaElement;
  expect(image.value).toBe("Generated image prompt.");

  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()).toBeDefined());
  expect(scriptPut().scenes[0]).not.toHaveProperty("image_prompt");
  expect(scriptPut().scenes[0]).not.toHaveProperty("motion_prompt");
  expect(scriptPut().setting).toBe("");

  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  const edited = (await screen.findByLabelText(/Prompt de l'image clé/)) as HTMLTextAreaElement;
  await userEvent.clear(edited);
  await userEvent.type(edited, "A quiet study.");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()?.scenes[0].image_prompt).toBe("A quiet study."));
  expect(scriptPut().scenes[0]).not.toHaveProperty("motion_prompt");
});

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

test("the image and the animation of a scene are two blocks: an animation edit sends only the motion", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  expect(await screen.findByText("1. Image de départ")).toBeTruthy();
  expect(screen.getByText("2. Animation")).toBeTruthy();
  expect(await screen.findByText(/0,0800 \$\/s, à l'animation/)).toBeTruthy();
  expect(screen.getAllByText(/Pas de mouvement écrit/).length).toBeGreaterThan(0);

  const motion = screen.getByLabelText(/de l'image de départ à la pose finale/) as HTMLTextAreaElement;
  await userEvent.type(motion, "The king eats slowly.");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(scriptPut()?.scenes[0].shot?.motion).toBe("The king eats slowly."));
  expect(scriptPut().scenes[0].shot?.frame).toBe("the king eats");
  expect(scriptPut().scenes[0]).not.toHaveProperty("image_prompt");
});

test("rewriting an animation asks first and the proposal only changes the draft until it is saved", async () => {
  render(<RunPage id="20261208_roi" />);
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  await userEvent.type(await screen.findByLabelText(/Consigne pour Claude/), "plus de foule");
  await userEvent.click(screen.getAllByRole("button", { name: "Réécrire l'animation avec Claude" })[0]);

  await waitFor(() =>
    expect(
      (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.some(
        ([url]) => String(url).endsWith("/scenes/0/motion"),
      ),
    ).toBe(true),
  );
  const sent = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls.find(([url]) =>
    String(url).endsWith("/scenes/0/motion"),
  );
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ hint: "plus de foule", confirmed: false });
  expect(scriptPut()).toBeUndefined();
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
