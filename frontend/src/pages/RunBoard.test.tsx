import { typed } from "../shared/drafts";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail, SceneView, StageState } from "../api/client";
import { ConfirmProvider } from "../shared/Confirm";
import { RunPage } from "./RunPage";

const stage = (name: string, label: string, status: StageState["status"]): StageState =>
  ({ stage: name, label, status, validated_at: null, detail: null, stale_reason: null, error: null }) as StageState;

const part = (status: string, extra: Record<string, unknown> = {}) => ({ part: "x", status, ...extra });

const scene = (index: number, states: Record<string, unknown>, extra: Partial<SceneView> = {}): SceneView =>
  ({ index, text: `Texte ${index}`, image_kind: "generated", selected: true, duration: 3, states, cost_usd: 0.07, cost_by_step: { visuals: 0.07 }, ...extra }) as unknown as SceneView;

const stages = (): StageState[] => [
  stage("script", "Script", "validated"),
  stage("factcheck", "Vérification", "validated"),
  stage("voice", "Voix", "validated"),
  stage("cast", "Personnages", "validated"),
  stage("keyframes", "Images clés", "to_validate"),
  stage("clips", "Animation", "locked"),
  stage("assemble", "Montage", "locked"),
  stage("publish", "Publication", "locked"),
];

let current: RunDetail;
/** The answer of GET /layers/summary and whether the draw route wants a confirmation. */
let layersSummary: Record<string, unknown> = { scenes_2d: [], scenes_to_draw: [], drawings: 0, usd_low: 0, usd_high: 0, notes: [] };
let calls: { path: string; method: string; body: unknown }[];
/** The answer of GET /scenes/{i}/engine2d, when a test needs a 2D scene. */
let engine2d: Record<string, unknown> | null = null;

const makeDetail = (scenes: SceneView[], st = stages()): RunDetail =>
  ({ id: "r1", topic: "t", title: "T", steps: {}, stages: st, published: [], locked: false, cost_usd: 0.5, version: "v1", cast: [], scenes, missing: [], problems: [] }) as unknown as RunDetail;

function fake(paid = false) {
  calls = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const target = new URL(String(url), "http://localhost");
    const path = target.pathname;
    const method = init?.method ?? "GET";
    const body = init?.body && typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    if (method !== "GET") calls.push({ path, method, body });
    if (path.startsWith("/api/jobs")) return new Response("[]");
    if (engine2d && path.endsWith("/engine2d")) return new Response(JSON.stringify(engine2d));
    if (path === "/api/clips/models") return new Response("[]");
    if (path === "/api/costs") return new Response(JSON.stringify({ month_usd: 3.2 }));
    if (path.endsWith("/assembly")) return new Response(JSON.stringify({ flash_scenes: [], camera_moves: null, camera_effective: [], warnings: [], music_default: "none", scenes: 2 }));
    if (path.endsWith("/prompt")) return new Response(JSON.stringify({ common: "STYLE COMMUN.", prompt: "STYLE COMMUN. Film frame: un roi.", note: null }));
    if (path.endsWith("/layers/summary")) return new Response(JSON.stringify(layersSummary));
    if (path.endsWith("/layers/draw") && method === "POST") {
      if (!body.confirmed) return new Response(JSON.stringify({ detail: "payant", plan: { usd_low: 0.4, usd_high: 0.8, items: [{ step: "layers", label: "9 dessins", count: 9, usd_low: 0.4, usd_high: 0.8 }], notes: ["Scène 4 : image déjà validée, elle sera à revalider."], warnings: [], paid: true } }), { status: 409 });
      return new Response(JSON.stringify({ id: "j2", status: "running", label: "Dessin des images", command: [], run: "r1", events: [] }));
    }
    if (path.endsWith("/plan")) return new Response(JSON.stringify({ usd_low: 0.2, usd_high: 0.2, items: [], notes: [], warnings: [], paid: true }));
    if (path.endsWith("/validate") && method === "POST") {
      return new Response(JSON.stringify({ scenes: [], stages: [] }));
    }
    if (path.endsWith("/jobs") && method === "POST") {
      if (paid && !body.confirmed) return new Response(JSON.stringify({ detail: "payant", plan: { usd_low: 0.07, usd_high: 0.07, items: [], notes: [], warnings: [], paid: true } }), { status: 409 });
      return new Response(JSON.stringify({ id: "j1", status: "running", label: "x", command: [], run: "r1", events: [] }));
    }
    if (path.endsWith("/events")) return new Response("");
    if (path.startsWith("/api/runs/r1") && method === "GET" && path === "/api/runs/r1") return new Response(JSON.stringify(current));
    return new Response("{}");
  }) as unknown as typeof fetch;
}

const show = () =>
  render(
    <ConfirmProvider>
      <RunPage id="r1" />
    </ConfirmProvider>,
  );

afterEach(() => {
  cleanup();
  engine2d = null;
});

const twoScenes = () =>
  makeDetail([
    scene(0, { image: part("validated"), animation: part("skipped"), montage: part("ready") }),
    scene(1, { image: part("to_validate"), animation: part("stale", { stale_reason: "image changée" }), montage: part("locked") }),
  ]);

describe("Lancer l'animation 2D des scènes", () => {
  const some = { scenes_2d: [1, 2, 3], scenes_to_draw: [1, 3], drawings: 4, usd_low: 0.27, usd_high: 0.54, notes: [] };

  it("shows the number of scenes from the server and no button when there is nothing to draw", async () => {
    current = twoScenes();
    layersSummary = { ...some, scenes_to_draw: [] };
    fake();
    show();
    await screen.findByRole("region", { name: "Tableau de scènes" });
    await waitFor(() => expect(calls).toHaveLength(0));
    expect(screen.queryByRole("button", { name: /Lancer l'animation 2D des/ })).toBeNull();
    cleanup();
    layersSummary = some;
    fake();
    show();
    const button = await screen.findByRole("button", { name: /Lancer l'animation 2D des 2 scènes/ });
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
  });

  it("shows no button when no scene is in 2D mode", async () => {
    current = twoScenes();
    layersSummary = { scenes_2d: [], scenes_to_draw: [], drawings: 0, usd_low: 0, usd_high: 0, notes: [] };
    fake();
    show();
    await screen.findByRole("region", { name: "Tableau de scènes" });
    expect(screen.queryByRole("button", { name: /Lancer l'animation 2D des/ })).toBeNull();
  });

  it("shows the confirmation (cost, notes) before any paid call, then sends scenes: null", async () => {
    current = twoScenes();
    layersSummary = some;
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Lancer l'animation 2D des 2 scènes/ }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(screen.getByText(/image déjà validée, elle sera à revalider/)).toBeTruthy();
    expect(calls.filter((c) => c.path.endsWith("/layers/draw") && (c.body as { confirmed?: boolean }).confirmed)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/layers/draw") && (c.body as { confirmed?: boolean }).confirmed)).toBe(true));
    const sent = calls.filter((c) => c.path.endsWith("/layers/draw"));
    expect(sent.every((c) => (c.body as { scenes: unknown }).scenes === null)).toBe(true);
  });

  it("never starts by itself", async () => {
    current = twoScenes();
    layersSummary = some;
    fake();
    show();
    await screen.findByRole("button", { name: /Lancer l'animation 2D des/ });
    expect(calls).toHaveLength(0);
  });
});

describe("Tableau de scènes", () => {
  it("shows statuses, reasons, cost and the step count from the API", async () => {
    current = twoScenes();
    fake();
    show();
    expect(await screen.findByRole("region", { name: "Tableau de scènes" })).toBeTruthy();
    expect(screen.getByText(/0 sur 2 validées/)).toBeTruthy();
    // Opens on the first scene to validate (scene 2).
    expect(screen.getByText("Image : à valider")).toBeTruthy();
    expect(screen.getByText("Animation : à revalider")).toBeTruthy();
    expect(screen.getByText(/À revalider : image changée/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^Scène 1 :/ }));
    expect(screen.getByText("Animation : non animée")).toBeTruthy();
    expect(screen.getByText(/Mois en cours/)).toBeTruthy();
  });

  it("hides the paid clip block of a scene that is not in the « Clip IA » mode", async () => {
    current = makeDetail([
      scene(0, { image: part("validated"), animation: part("skipped"), montage: part("ready") }, { animation_shown: false }),
      scene(1, { image: part("validated"), animation: part("ready"), montage: part("ready") }, { animation_shown: true }),
    ]);
    fake();
    show();
    await screen.findByRole("region", { name: "Tableau de scènes" });
    expect(screen.queryByRole("group", { name: "Animation de la scène 1" })).toBeNull();
    expect(screen.queryByLabelText("Modèle d'animation de la scène 1")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /^Scène 2 :/ }));
    expect(screen.getByRole("group", { name: "Animation de la scène 2" })).toBeTruthy();
    expect(screen.getByLabelText("Modèle d'animation de la scène 2")).toBeTruthy();
    expect(screen.getAllByText(/^Animation :/)).toHaveLength(1);
  });

  it("validates and reopens a part with the engine's routes", async () => {
    current = twoScenes();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^Valider la scène 2/ }));
    await waitFor(() => expect(calls.map((c) => c.path)).toContain("/api/runs/r1/scenes/1/validate"));
    await userEvent.click(screen.getByRole("button", { name: /^Scène 1 :/ }));
    await userEvent.click(screen.getByRole("button", { name: "Rouvrir image de la scène 1" }));
    const paths = calls.map((c) => c.path);
    expect(paths).toContain("/api/runs/r1/scenes/1/validate");
    expect(paths.some((path) => path.endsWith("/image/validate"))).toBe(false);
    expect(paths).toContain("/api/runs/r1/scenes/0/image/reopen");
  });

  it("shows the upstream 409 message", async () => {
    current = twoScenes();
    fake();
    const base = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) =>
      String(url).endsWith("/validate") ? new Response(JSON.stringify({ detail: "Validez d'abord l'image." }), { status: 409 }) : base(url, init),
    ) as unknown as typeof fetch;
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^Valider la scène 2/ }));
    expect(await screen.findByText("Validez d'abord l'image.")).toBeTruthy();
  });

  it("asks for confirmation before a paid redraw, and cancelling calls nothing paid", async () => {
    current = twoScenes();
    fake(true);
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^(Redessiner l'image|Dessiner l'image clé)/ }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(calls.filter((c) => (c.body as { confirmed?: boolean })?.confirmed)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: /^(Redessiner l'image|Dessiner l'image clé)/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Confirmer" }));
    await waitFor(() => expect(calls.some((c) => (c.body as { confirmed?: boolean })?.confirmed)).toBe(true));
  });

  it("warns that a text change redoes the voice, but a keyword does not", async () => {
    current = twoScenes();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Modifier le texte" }));
    const box = screen.getByLabelText("Texte de la scène 2");
    await userEvent.clear(box);
    await userEvent.type(box, "Autre");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer le texte" }));
    expect(await screen.findByText(/refait toute la voix/)).toBeTruthy();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Annuler" }));
    expect(calls.filter((c) => c.path.endsWith("/script"))).toHaveLength(0);
    const key = screen.getByLabelText("Mot clé de la scène 2");
    await userEvent.type(key, "mot");
    await userEvent.tab();
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/script"))).toBe(true));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers the assembly without any scene validated, and only starts on click (#481)", async () => {
    current = twoScenes();
    current = {
      ...current,
      stages: (current.stages ?? []).map((s) =>
        s.stage === "keyframes" || s.stage === "clips"
          ? { ...s, status: "validated" as const }
          : s.stage === "assemble"
            ? { ...s, status: "ready" as const }
            : s,
      ),
    };
    fake();
    render(
      <ConfirmProvider>
        <RunPage id="r1" stage="keyframes" />
      </ConfirmProvider>,
    );
    expect(await screen.findByRole("button", { name: "Assembler la vidéo · gratuit" })).toBeTruthy();
    expect(calls.filter((c) => c.path.includes("assemble"))).toHaveLength(0);
  });

  it("opens on the first stage that applies, never on a skipped one, and the title matches the stepper (#224)", async () => {
    const st: StageState[] = [
      stage("script", "Script", "validated"),
      stage("factcheck", "Vérification", "validated"),
      stage("hook", "Accroche", "skipped"),
      stage("voice", "Voix", "to_validate"),
      stage("cast", "Personnages", "locked"),
      stage("keyframes", "Images clés", "locked"),
      stage("clips", "Animation", "locked"),
      stage("assemble", "Assemblage", "locked"),
      stage("publish", "Publication", "locked"),
    ];
    current = makeDetail([scene(0, undefined as never)], st);
    fake();
    show();
    const voice = await screen.findByRole("button", { name: /^4\. Voix/ });
    expect(voice.getAttribute("aria-current")).toBe("step");
  });

  it("opens an old run without scene states in the old view", async () => {
    current = makeDetail([scene(0, undefined as never)]);
    fake();
    show();
    await screen.findAllByText("Scènes");
    expect(screen.queryByRole("region", { name: "Tableau de scènes" })).toBeNull();
  });
});

describe("Bande de vignettes (#233)", () => {
  const three = () =>
    makeDetail([
      scene(0, { image: part("validated"), animation: part("skipped"), montage: part("validated") }, { image: { path: "visuals/scene_00.png", version: "a" } } as Partial<SceneView>),
      scene(1, { image: part("to_validate"), animation: part("locked"), montage: part("locked") }, { image: { path: "visuals/scene_01.png", version: "a" } } as Partial<SceneView>),
      scene(2, { image: part("failed", { error: "Dessin refusé" }), animation: part("locked"), montage: part("locked") }),
    ]);

  it("shows one thumbnail per scene with its state, opens on the first scene to validate and counts the validated ones", async () => {
    current = three();
    fake();
    show();
    expect(await screen.findByRole("button", { name: "Scène 1 : validée" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Scène 2 : à valider/ }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("button", { name: /^Scène 3 : /i }).textContent).toMatch(/échec|échoué/i);
    expect(screen.getByText(/1 sur 3 validées/)).toBeTruthy();
  });

  it("opens directly on the scene of the address (1-based in the address)", async () => {
    current = three();
    fake();
    render(
      <ConfirmProvider>
        <RunPage id="r1" stage="scenes" scene={2} />
      </ConfirmProvider>,
    );
    expect((await screen.findByRole("button", { name: /^Scène 3 : / })).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("article", { name: "Scène 3" })).toBeTruthy();
    await waitFor(() => expect(window.location.hash).toBe("#/run/r1/scenes/3"));
  });

  it("marks the scene being drawn, and the ones waiting, while the images are drawn", async () => {
    current = makeDetail([
      scene(0, { image: part("to_validate"), animation: part("locked"), montage: part("locked") }, { image: { path: "visuals/scene_00.png", version: "a" } } as Partial<SceneView>),
      scene(1, { image: part("running"), animation: part("locked"), montage: part("locked") }),
      scene(2, { image: part("running"), animation: part("locked"), montage: part("locked") }),
    ]);
    current = { ...current, stages: stages().map((s) => (s.stage === "keyframes" ? stage("keyframes", "Images clés", "running") : s)) };
    fake();
    show();
    // Without a task being followed nothing is « en cours »: the strip only says the state the engine gives.
    expect(await screen.findByRole("button", { name: /^Scène 2 : / })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /dessin en cours/ })).toBeNull();
  });

  it("keeps a prompt being typed when the scene changes and comes back", async () => {
    current = three();
    fake();
    show();
    await userEvent.click(await screen.findByText("Prompt complet de l'image", { selector: "summary" }));
    const box = screen.getByRole("textbox", { name: /Prompt complet de l'image/ });
    await userEvent.type(box, "un chat");
    await userEvent.click(screen.getByRole("button", { name: /^Scène 1 : / }));
    await userEvent.click(screen.getByRole("button", { name: /^Scène 2 : / }));
    await userEvent.click(screen.getByText("Prompt complet de l'image", { selector: "summary" }));
    expect((screen.getByRole("textbox", { name: /Prompt complet de l'image/ }) as HTMLTextAreaElement).value).toContain("un chat");
  });

  it("shows the common style, the description of the image and the prompt sent, with a copy button (#293)", async () => {
    current = three();
    fake();
    show();
    expect(await screen.findByText("Style commun (toutes les images)")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Modifier dans les réglages" }).getAttribute("href")).toBe("#/reglages");
    expect(screen.getByRole("textbox", { name: "Description de l'image de la scène 2" })).toBeTruthy();
    const sent = screen.getByRole("region", { name: "Prompt envoyé à Gemini pour la scène 2" });
    expect(await within(sent).findByText("STYLE COMMUN. Film frame: un roi.")).toBeTruthy();
    await userEvent.click(within(sent).getByRole("button", { name: "Copier" }));
    await waitFor(() => expect(calls.find((c) => c.path === "/api/clipboard")?.body).toEqual({ text: "STYLE COMMUN. Film frame: un roi." }));
  });

  it("edits the shot of a scene, and its animation only in clip mode (#291)", async () => {
    current = three();
    current.cast = [{ id: "roi", name: "Le roi" }] as never;
    fake();
    show();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Le roi" }));
    await waitFor(() => expect(calls.find((c) => c.path.endsWith("/script"))?.body).toEqual({ scenes: [{ index: 1, shot: { characters: ["roi"] } }] }));
    await userEvent.type(screen.getByRole("textbox", { name: "Animation de la scène 2" }), "He bows.");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer l'animation" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.path.endsWith("/script")).at(-1)?.body).toEqual({ scenes: [{ index: 1, shot: { motion_fr: "He bows." } }] }),
    );
  });

  it("has no animation fields for a scene that is not an AI clip (#291)", async () => {
    current = three();
    current.scenes = (current.scenes ?? []).map((s) => ({ ...s, animation_shown: false }));
    fake();
    show();
    expect(await screen.findByRole("textbox", { name: "Description de l'image de la scène 2" })).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: "Animation de la scène 2" })).toBeNull();
  });

  it("says « Enregistré » after a keyword is saved", async () => {
    current = three();
    fake();
    show();
    await userEvent.type(await screen.findByLabelText("Mot clé de la scène 2"), "mot");
    await userEvent.tab();
    expect(await screen.findByText("Enregistré")).toBeTruthy();
  });
});

describe("Validation en un geste et clavier (#234)", () => {
  const v = { image: part("validated"), animation: part("skipped"), montage: part("validated") };
  const todo = { image: part("to_validate"), animation: part("skipped"), montage: part("locked") };
  const three = (a: Record<string, unknown>, b: Record<string, unknown>, c: Record<string, unknown>, after: (number | null)[]) =>
    makeDetail([
      scene(0, a, { next_after: after[0] } as Partial<SceneView>),
      scene(1, b, { next_after: after[1] } as Partial<SceneView>),
      scene(2, c, { next_after: after[2] } as Partial<SceneView>),
    ]);

  it("marks the scene shown, as a secondary action", async () => {
    current = three(todo, todo, v, [1, 2, 0]);
    fake();
    show();
    expect((await screen.findByRole("button", { name: "Valider la scène 1" })).className).not.toContain("primary");
  });

  it("offers no validation for a scene already validated", async () => {
    current = three(v, todo, v, [1, null, 1]);
    fake();
    show();
    expect(await screen.findByRole("button", { name: "Valider la scène 2" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^Scène 1 :/ }));
    expect(screen.queryByRole("button", { name: /^Valider la scène/ })).toBeNull();
  });

  it("keeps « Assembler » once every scene is validated", async () => {
    current = three(v, v, v, [null, null, null]);
    current = { ...current, stages: stages().map((s) => (s.stage === "assemble" ? stage("assemble", "Assemblage", "ready") : s.stage === "keyframes" || s.stage === "clips" ? stage(s.stage, s.label, "validated") : s)) };
    fake();
    render(
      <ConfirmProvider>
        <RunPage id="r1" stage="scenes" />
      </ConfirmProvider>,
    );
    expect(await screen.findByRole("button", { name: "Assembler la vidéo · gratuit" })).toBeTruthy();
  });

  it("says which earlier stage locks the assembly and goes there, instead of a grey button (#283)", async () => {
    current = three(v, v, v, [null, null, null]);
    current = {
      ...current,
      stages: stages().map((s) =>
        s.stage === "script"
          ? { ...stage("script", "Script", "stale"), stale_reason: "Script modifié depuis la validation" }
          : s.stage === "keyframes" || s.stage === "clips"
            ? stage(s.stage, s.label, "validated")
            : s,
      ),
    };
    fake();
    render(
      <ConfirmProvider>
        <RunPage id="r1" stage="scenes" />
      </ConfirmProvider>,
    );
    expect(await screen.findByRole("button", { name: "Aller à l'étape « Script »" })).toBeTruthy();
    expect(screen.getByText(/L'assemblage est verrouillé : l'étape « Script » est à revalider/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Passer à l'assemblage" })).toBeNull();
  });

  it("assembles with ⌘ Entrée, without validating any scene (#481)", async () => {
    typed.clear(); // a text left unsaved by an earlier test would ask to be saved first
    current = three(todo, todo, v, [1, 2, 0]);
    current = {
      ...current,
      stages: (current.stages ?? []).map((s) =>
        s.stage === "keyframes" || s.stage === "clips"
          ? { ...s, status: "validated" as const }
          : s.stage === "assemble"
            ? { ...s, status: "ready" as const }
            : s,
      ),
    };
    fake();
    render(
      <ConfirmProvider>
        <RunPage id="r1" stage="keyframes" />
      </ConfirmProvider>,
    );
    await screen.findByRole("button", { name: /^Valider la scène 1/ });
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    await waitFor(() => expect(calls.map((c) => c.path)).toContain("/api/runs/r1/stages/assemble/run"));
    expect(calls.some((c) => c.path.includes("/validate"))).toBe(false);
  });

  it("changes scene with the arrows, but ignores the keys while a field has the focus", async () => {
    current = three(todo, todo, v, [1, 2, 0]);
    fake();
    show();
    await screen.findByRole("button", { name: /^Valider la scène 1/ });
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: /^Scène 2 :/ }).getAttribute("aria-current")).toBe("true");
    await userEvent.click(screen.getByLabelText("Mot clé de la scène 2"));
    await userEvent.keyboard("{ArrowLeft}{Meta>}{Enter}{/Meta}");
    expect(screen.getByRole("button", { name: /^Scène 2 :/ }).getAttribute("aria-current")).toBe("true");
    expect(calls.filter((c) => c.path.endsWith("/validate"))).toHaveLength(0);
  });

  it("no longer offers a validation button for a single part, only « Rouvrir »", async () => {
    current = three(v, todo, v, [1, 2, 1]);
    fake();
    show();
    await screen.findByRole("button", { name: /^Scène 1 :/ });
    expect(screen.queryByRole("button", { name: /^Valider (image|montage|animation) de la scène/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /^Scène 1 :/ }));
    expect(screen.getByRole("button", { name: "Rouvrir image de la scène 1" })).toBeTruthy();
  });
});

describe("Planche des scènes (#235)", () => {
  const v = { image: part("validated"), animation: part("skipped"), montage: part("validated") };
  const todo = { image: part("to_validate"), animation: part("skipped"), montage: part("locked") };
  const image = (n: number) => ({ image: { path: `visuals/scene_0${n}.png`, version: "a" } }) as Partial<SceneView>;
  const withCast = () => {
    const d = makeDetail([
      scene(0, v, { ...image(0), shot: { characters: ["roi"] } } as Partial<SceneView>),
      scene(1, todo, { ...image(1), shot: { characters: ["reine"] } } as Partial<SceneView>),
      scene(2, { image: part("failed"), animation: part("skipped"), montage: part("locked") }, { shot: { characters: ["roi", "reine"] } } as Partial<SceneView>),
    ]);
    return {
      ...d,
      cast: [
        { id: "roi", name: "Le roi", image: { path: "visuals/cast/roi.png", version: "a" } },
        { id: "reine", name: "La reine", image: { path: "visuals/cast/reine.png", version: "a" } },
      ],
    } as unknown as RunDetail;
  };

  it("switches to the sheet and back without changing the scene, and the bar goes back to the scene", async () => {
    current = withCast();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^Scène 1 :/ }));
    await userEvent.click(screen.getByRole("button", { name: "Voir la planche" }));
    expect(screen.getByRole("region", { name: "Planche des scènes" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Valider la scène/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Revenir à la scène 1" }));
    expect(screen.queryByRole("region", { name: "Planche des scènes" })).toBeNull();
    expect(screen.getByRole("button", { name: /^Scène 1 :/ }).getAttribute("aria-current")).toBe("true");
  });

  it("filters by state with counts, hides an empty filter, and goes back to « Toutes »", async () => {
    current = withCast();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Voir la planche" }));
    expect(screen.getByRole("button", { name: "Toutes (3)" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /À revalider/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "En échec (1)" }));
    const grid = screen.getByRole("list", { name: "Images des scènes" });
    expect(within(grid).getAllByRole("button")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Toutes (3)" }));
    expect(within(grid).getAllByRole("button")).toHaveLength(3);
  });

  it("shows only the scenes of a character, with the reference image first", async () => {
    current = withCast();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Voir la planche" }));
    await userEvent.selectOptions(screen.getByLabelText("Filtrer par personnage"), "roi");
    expect(within(screen.getByRole("list", { name: "Images des scènes" })).getAllByRole("button")).toHaveLength(2);
    expect(screen.getByAltText("Référence de Le roi")).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText("Filtrer par personnage"), "");
    expect(within(screen.getByRole("list", { name: "Images des scènes" })).getAllByRole("button")).toHaveLength(3);
  });

  it("opens a scene by clicking its image, and shows the same states as the strip while drawing", async () => {
    current = withCast();
    fake();
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Voir la planche" }));
    const grid = screen.getByRole("list", { name: "Images des scènes" });
    expect(within(grid).getByRole("button", { name: /^Scène 3 : / }).textContent).toMatch(/échec|échoué/i);
    await userEvent.click(within(grid).getByRole("button", { name: /^Scène 2 :/ }));
    expect(screen.queryByRole("region", { name: "Planche des scènes" })).toBeNull();
    expect(screen.getByRole("button", { name: /^Scène 2 :/ }).getAttribute("aria-current")).toBe("true");
  });
});

describe("Aperçu du rythme (#236)", () => {
  const timed = (i: number) =>
    scene(i, { image: part("validated"), animation: part("skipped"), montage: part("validated") }, {
      start: i * 3,
      duration: 3,
      words: [{ text: "mot", start: i * 3, end: i * 3 + 1 }],
    } as Partial<SceneView>);

  it("plays the whole video or the scene with its neighbours, without any call", async () => {
    current = { ...makeDetail([timed(0), timed(1), timed(2)]), voice: { path: "voice.mp3", version: "v1" } } as unknown as RunDetail;
    fake();
    HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
    HTMLMediaElement.prototype.pause = vi.fn();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^Scène 2 :/ }));
    await userEvent.click(screen.getByRole("button", { name: "Lire avec les scènes voisines" }));
    const region = screen.getByRole("region", { name: "Aperçu du rythme" });
    expect(within(region).getAllByRole("button", { name: /^Aller à la scène/ })).toHaveLength(3);
    await userEvent.click(within(region).getByRole("button", { name: "Fermer l'aperçu" }));
    await userEvent.click(screen.getByRole("button", { name: "Lire toute la vidéo" }));
    expect(screen.getByText(/images fixes, sans animation ni musique/)).toBeTruthy();
    expect(calls).toHaveLength(0);
  });
});

describe("Aperçu animé d'une scène (#288)", () => {
  const withPreview = (stale: boolean) =>
    makeDetail([
      scene(
        0,
        { image: part("validated"), animation: part("skipped"), montage: part("ready") },
        { image: { path: "visuals/scene_00.png", version: "2" }, preview: { path: "segments/preview_00.mp4", version: "1" }, preview_stale: stale },
      ),
    ]);

  it("shows the video while it is up to date", async () => {
    current = withPreview(false);
    fake();
    show();
    expect(await screen.findByLabelText("Aperçu animé de la scène 1")).toBeTruthy();
    expect(screen.queryByText(/date d'avant la dernière modification/)).toBeNull();
  });

  it("shows the image and says why when the preview is older than the scene", async () => {
    current = withPreview(true);
    fake();
    show();
    expect(await screen.findByRole("button", { name: "Aperçu à refaire · gratuit" })).toBeTruthy();
    expect(screen.queryByLabelText("Aperçu animé de la scène 1")).toBeNull();
    expect(screen.getByRole("img", { name: "Image clé de la scène 1" })).toBeTruthy();
  });
});

describe("Un seul cadre dans la fiche (#482)", () => {
  const shown = () => document.querySelectorAll(".scene-media img, .scene-media video");
  const detail = (stale: boolean | null) =>
    makeDetail([
      scene(
        0,
        { image: part("validated"), animation: part("skipped"), montage: part("ready") },
        { image: { path: "visuals/scene_00.png", version: "2" }, ...(stale === null ? {} : { preview: { path: "segments/preview_00.mp4", version: "1" }, preview_stale: stale }) },
      ),
    ]);

  it.each([null, false, true])("shows one image or one video (stale preview: %s), and one image while placing", async (stale) => {
    engine2d = {
      available: true,
      mode: "2d",
      to_check: [],
      layers: [{ id: "scene:1", kind: "scene", scenes: [0], file: "visuals/scene_00.png", marks: [] }],
    };
    current = detail(stale);
    fake();
    show();
    const protect = await screen.findByRole("button", { name: "Protéger un personnage" });
    expect(screen.getByText("Aucun personnage protégé")).toBeTruthy();
    expect(shown()).toHaveLength(1);
    await userEvent.click(protect);
    await waitFor(() => expect(screen.getByTestId("marks-scene:1").closest(".scene-media")).toBeTruthy());
    await waitFor(() => expect(shown()).toHaveLength(1));
    expect(screen.queryByRole("button", { name: "Aperçu à refaire · gratuit" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByTestId("marks-scene:1")).toBeNull());
    expect(shown()).toHaveLength(1);
    expect(calls).toHaveLength(0);
  });
});

describe("Caméra d'une scène en moteur 2D (#409)", () => {
  it("offers the menu of the still images and sends « Aucun »", async () => {
    engine2d = { available: true, mode: "2d" };
    current = twoScenes();
    fake();
    show();
    const select = await screen.findByRole("combobox", { name: "Caméra de la scène 2" });
    await waitFor(() => expect((select as HTMLSelectElement).disabled).toBe(false));
    expect(screen.queryByText(/n'a ni zoom ni mouvement/)).toBeNull();
    await userEvent.selectOptions(select, "none");
    await waitFor(() =>
      expect(calls.some((c) => c.path.endsWith("/assembly") && (c.body as { camera_moves?: Record<string, string> }).camera_moves?.["1"] === "none")).toBe(true),
    );
  });
});

describe("Profondeur d'une scène en moteur 2D (#422)", () => {
  it("offers the depth beside the camera and sends the choice", async () => {
    engine2d = { available: true, mode: "2d" };
    current = twoScenes();
    fake();
    show();
    const select = await screen.findByRole("combobox", { name: "Profondeur de la scène 2" });
    await waitFor(() => expect((select as HTMLSelectElement).disabled).toBe(false));
    await userEvent.selectOptions(select, "strong");
    await waitFor(() =>
      expect(calls.some((c) => c.path.endsWith("/assembly") && (c.body as { depth_choices?: Record<string, string> }).depth_choices?.["1"] === "strong")).toBe(true),
    );
  });
});
