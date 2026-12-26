import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail, StageState } from "../../api/client";
import { ConfirmProvider } from "../../shared/Confirm";
import { RunPage } from "../../pages/RunPage";

const stage = (name: string, label: string, status: StageState["status"]): StageState =>
  ({ stage: name, label, status, validated_at: null, detail: null, stale_reason: null, error: null }) as StageState;

const names: [string, string][] = [
  ["script", "Script"],
  ["factcheck", "Vérification"],
  ["voice", "Voix"],
  ["cast", "Personnages"],
  ["keyframes", "Images clés"],
  ["clips", "Animation"],
  ["assemble", "Montage"],
  ["publish", "Publication"],
];
const stagesWith = (first: StageState["status"]): StageState[] =>
  names.map(([n, l], i) => stage(n, l, i === 0 ? first : "locked"));

const scene = (index: number, text: string, beat: string, extra: object = {}) => ({
  index,
  text,
  beat,
  claims: index === 0 ? ["Le roi est mort en 1700."] : [],
  shot: { frame: "Le roi devant un trône", motion: "Il se lève", camera: "slow_push_in", light: "bougies", characters: ["roi"] },
  image_kind: "missing",
  selected: true,
  animation_shown: true, preview_stale: false, delivery: "neutral",
  words: [],
  ...extra,
});

const detail = (first: StageState["status"], extra: Partial<RunDetail> = {}): RunDetail =>
  ({
    id: "20261208_roi",
    topic: "Le roi",
    brief: "",
    title: "Le roi 👑",
    description: "d",
    hashtags: [],
    steps: {},
    stages: stagesWith(first),
    published: [],
    locked: false,
    target_duration: [35, 50],
    max_scene_words: 18,
    max_hook_words: 12,
    script_check: { valid: true, problems: ["Le hook fait 14 mots (12 maximum)."], duration: 42.4 },
    cast: [{ id: "roi", name: "Le roi", real_person: true, look: "Une couronne dorée", image_kind: "missing" }],
    scenes: [
      scene(0, "Le roi [sighs] mange un sandwich très long aujourd'hui même ici là, devant tout le monde.", "hook", { image_prompt: "à la main" }),
      scene(1, "Il perd tout.", "turn"),
    ],
    missing: [],
    problems: [],
    ...extra,
  }) as unknown as RunDetail;

let current: RunDetail;
let saves = 0;

beforeEach(() => {
  saves = 0;
  window.location.hash = "";
  window.localStorage.clear();
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.startsWith("/api/jobs")) return new Response("[]", { status: 200 });
    if (path === "/api/clips/models") return new Response("[]", { status: 200 });
    if (path.endsWith("/plan")) return new Response(JSON.stringify({ action: "x", items: [], usd_low: 0, usd_high: 0, notes: [], paid: false }), { status: 200 });
    if (path.endsWith("/script/check")) return new Response(JSON.stringify({ valid: true, problems: [], duration: null }), { status: 200 });
    if (path.endsWith("/script") && init?.method === "PUT") {
      saves += 1;
      return new Response(JSON.stringify({ check: { valid: true, problems: [], duration: null }, plan: { action: "resume", items: [], usd_low: 0, usd_high: 0, notes: [], paid: false } }), { status: 200 });
    }
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
});

afterEach(() => cleanup());

const open = () =>
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="script" />
    </ConfirmProvider>,
  );

test("the script is readable without a click: spoken text without audio tags, beat in French, cast, claims", async () => {
  current = detail("to_validate");
  open();
  const first = await screen.findByLabelText("Scène 1 du script");
  expect(within(first).getByText(/Le roi mange un sandwich/)).toBeTruthy();
  expect(first.textContent).not.toContain("[sighs]");
  expect(within(first).getByText("Accroche")).toBeTruthy();
  expect(within(first).getByText("Le roi est mort en 1700.")).toBeTruthy();
  expect(within(first).getByText(/Avec : Le roi/)).toBeTruthy();
  expect(within(screen.getByLabelText("Scène 2 du script")).getByText("Retournement")).toBeTruthy();
  // No title, cast, publication nor mood block any more (#407).
  for (const gone of ["Personnages", "Publication", "Ambiance"]) expect(screen.queryByRole("heading", { name: gone })).toBeNull();
  expect(screen.queryByText("personne réelle")).toBeNull();
  expect(screen.queryByText(/palette/)).toBeNull();
});

test("the header gives the estimated duration, the words, the target and the engine's warnings", async () => {
  current = detail("to_validate");
  open();
  expect(await screen.findByText(/~42 s · 18 mots \(cible 35-50 s\)/)).toBeTruthy();
  expect(within(screen.getByLabelText("Avertissements sur le script")).getByText("Le hook fait 14 mots (12 maximum).")).toBeTruthy();
  expect(within(screen.getByLabelText("Scène 1 du script")).getByText("15 mots : trop long")).toBeTruthy();
});

test("the script holds only texts: no shot when the run has the scene board (#291)", async () => {
  const states = { image: { part: "image", status: "locked" } };
  current = detail("to_validate");
  current = { ...current, scenes: (current.scenes ?? []).map((s) => ({ ...s, states })) } as RunDetail;
  open();
  const first = await screen.findByLabelText("Scène 1 du script");
  expect(first.querySelector("details")).toBeNull();
  expect(first.textContent).not.toContain("Le roi devant un trône");
});

test("a scene over the limit is marked; a run without the scene board keeps its plan, folded", async () => {
  current = detail("to_validate");
  open();
  const first = await screen.findByLabelText("Scène 1 du script");
  expect(within(first).getByText(/trop long/)).toBeTruthy();
  const plan = first.querySelector("details") as HTMLDetailsElement;
  expect(plan.open).toBe(false);
  expect(plan.textContent).toContain("Le roi devant un trône");
  expect(plan.textContent).toContain("Il se lève");
  expect(plan.textContent).toContain("lente avancée");
  expect(plan.textContent).toContain("prompt modifié à la main");
});

test.each(["to_validate", "validated", "stale"] as const)("« Modifier le script » is there for a %s stage", async (status) => {
  current = detail(status);
  open();
  expect((await screen.findByRole("button", { name: "Modifier le script" }) as HTMLButtonElement).disabled).toBe(false);
});

test("while a task runs on the video, editing is off but reading stays", async () => {
  current = detail("to_validate", { locked: true });
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.startsWith("/api/jobs")) return new Response(JSON.stringify([{ id: "j", status: "running", events: [], command: [], label: "x" }]), { status: 200 });
    if (path === "/api/clips/models") return new Response("[]", { status: 200 });
    if (path.endsWith("/plan")) return new Response(JSON.stringify({ action: "x", items: [], usd_low: 0, usd_high: 0, notes: [], paid: false }), { status: 200 });
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
  open();
  const button = (await screen.findByRole("button", { name: "Modifier le script" })) as HTMLButtonElement;
  await waitFor(() => expect(button.disabled).toBe(true));
  expect(screen.getByText("Une tâche est en cours sur cette vidéo.")).toBeTruthy();
  expect(screen.getByLabelText("Scène 1 du script")).toBeTruthy();
});

test("the button opens the editor in place of the reading, and saving comes back to the reading", async () => {
  current = detail("to_validate");
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  expect(screen.queryByLabelText("Scène 1 du script")).toBeNull();
  await userEvent.click(await screen.findByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(saves).toBe(1));
  expect(await screen.findByLabelText("Scène 1 du script")).toBeTruthy();
});

const review = {
  summary: "Un roi renonce au trône pour une Américaine.",
  clear: false,
  rewritten: true,
  outdated: false,
  missed: ["Il aime une divorcée."],
  issues: [{ scene: 1, kind: "who", kind_label: "qui est-ce ?", explanation: "Qui est « il » ?", suggestion: "Nomme le roi." }],
};

test("the Script stage shows what the viewer must understand and the reading, with points linked to scenes", async () => {
  current = detail("to_validate", {
    essentials: [{ fact: "Le roi abdique.", scenes: [0] }],
    review,
  } as Partial<RunDetail>);
  open();
  const essentials = await screen.findByText("Ce que le spectateur doit comprendre · 1 point");
  expect((essentials.closest("details") as HTMLDetailsElement).open).toBe(false);
  const summary = screen.getByText(/^Relecture · \d+ remarques?$/);
  expect((summary.closest("details") as HTMLDetailsElement).open).toBe(false);
  expect(screen.getByText("Relecture orthographique · pas encore faite")).toBeTruthy();
  expect(screen.getByText("Le roi abdique.")).toBeTruthy();
  const box = screen.getByLabelText("Relecture du script");
  expect(within(box).getByText("Un roi renonce au trône pour une Américaine.")).toBeTruthy();
  expect(within(box).getByText(/Réécrit automatiquement/)).toBeTruthy();
  expect(within(box).getByText(/Qui est « il » \?/)).toBeTruthy();
  expect(within(box).getByText(/Pas comprise à l'écoute : Il aime une divorcée\./)).toBeTruthy();
  expect(within(screen.getByLabelText("Scène 2 du script")).getByText("qui est-ce ?")).toBeTruthy();
  expect(within(box).queryByText("Le texte a changé depuis la relecture.")).toBeNull();
});

test("an outdated reading says so", async () => {
  current = detail("to_validate", { review: { ...review, outdated: true } } as Partial<RunDetail>);
  open();
  expect(await screen.findByText("Le texte a changé depuis la relecture.")).toBeTruthy();
});

test("« Relire » asks for the cost, then starts the reading only once confirmed and opens its block (#407)", async () => {
  current = detail("to_validate", { review: { ...review, outdated: true } } as Partial<RunDetail>);
  const bodies: unknown[] = [];
  const base = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.endsWith("/script/review")) {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      if (!body.confirmed) {
        return new Response(
          JSON.stringify({ detail: "Cette action est payante.", plan: { action: "review", items: [], usd_low: 0.02, usd_high: 0.02, notes: [], paid: true } }),
          { status: 409 },
        );
      }
      return new Response(JSON.stringify({ id: "j1", status: "running", events: [], command: ["review"], label: "Relire le script" }), { status: 200 });
    }
    return base(url, init);
  }) as typeof fetch;
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Relire" }));
  await userEvent.click(await screen.findByRole("button", { name: /Confirmer|Continuer|Lancer|Oui/ }));
  await waitFor(() => expect(bodies).toEqual([{ confirmed: false }, { confirmed: true }]));
  await waitFor(() => expect((screen.getByText(/^Relecture ·/).closest("details") as HTMLDetailsElement).open).toBe(true));
});

test("the key word of a scene is picked out in the script", async () => {
  current = detail("to_validate", {
    scenes: [
      scene(0, "Le roi perd tout. Soudain, tout bascule.", "hook", { emphasis: "soudain" }),
      scene(1, "Il perd tout.", "turn"),
    ],
  } as Partial<RunDetail>);
  open();
  const first = await screen.findByLabelText("Scène 1 du script");
  const mark = first.querySelector("mark.emphasis");
  expect(mark?.textContent).toBe("Soudain");
  expect(screen.getByLabelText("Scène 2 du script").querySelector("mark")).toBeNull();
});

test("the editor has a « Mot clé » field per scene, sent only when it changed", async () => {
  current = detail("to_validate", {
    scenes: [scene(0, "Le roi perd tout. Soudain, tout bascule.", "hook", { emphasis: "soudain" }), scene(1, "Il perd tout.", "turn")],
  } as Partial<RunDetail>);
  const patches: { scenes: Record<string, unknown>[] }[] = [];
  const base = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.endsWith("/script") && init?.method === "PUT") patches.push(JSON.parse(String(init.body)));
    return base(url, init);
  }) as typeof fetch;
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  const fields = (await screen.findAllByLabelText(/Mot clé \(facultatif/)) as HTMLInputElement[];
  expect(fields).toHaveLength(2);
  expect(fields[0].value).toBe("soudain");
  expect(fields[1].value).toBe("");
  await userEvent.type(fields[1], "tout");
  await userEvent.click(await screen.findByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(patches).toHaveLength(1));
  const [first, second] = patches[0].scenes;
  expect("emphasis" in first).toBe(false);
  expect(second.emphasis).toBe("tout");
});

const fit = (verdict: string) => ({
  needed_seconds: [68, 82],
  verdict,
  reason: "Trois affaires s'enchaînent.",
  suggested: [70, 80],
});

test("a script that fits shows one discreet line and no warning box", async () => {
  current = detail("to_validate", { fit: fit("ok") } as Partial<RunDetail>);
  open();
  const box = await screen.findByLabelText("Durée du script");
  expect(box.textContent).toContain("Durée visée 35-50 s");
  expect(box.textContent).toContain("script ~42 s");
  expect(within(box).queryByRole("button")).toBeNull();
});

test("a subject too long for the duration warns, suggests another one, and keeps the script on request", async () => {
  current = detail("to_validate", { fit: fit("too_long") } as Partial<RunDetail>);
  open();
  const box = await screen.findByLabelText("Durée du script");
  expect(box.textContent).toContain("70-80 s");
  expect(box.textContent).toContain("Trois affaires s'enchaînent.");
  expect(within(box).getByRole("button", { name: "Réécrire en 70-80 s" })).toBeTruthy();
  await userEvent.click(within(box).getByRole("button", { name: "Garder ce script" }));
  expect(within(screen.getByLabelText("Durée du script")).queryByRole("button")).toBeNull();
});

test("a script more than 15 % off the duration is flagged even without a judgement", async () => {
  current = detail("to_validate", {
    script_check: { valid: true, problems: [], duration: 100, duration_off: "too_long" },
  } as Partial<RunDetail>);
  open();
  const box = await screen.findByLabelText("Durée du script");
  expect(box.textContent).toContain("plus long que la durée visée");
});

test("« Réécrire en X s » asks for the plan, then starts the rewrite with the duration", async () => {
  current = detail("to_validate", { fit: fit("too_long") } as Partial<RunDetail>);
  const bodies: Record<string, unknown>[] = [];
  const base = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.endsWith("/jobs") && init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      bodies.push(body);
      if (!body.confirmed) {
        return new Response(
          JSON.stringify({ detail: "x", plan: { action: "regenerate script", items: [], usd_low: 0.1, usd_high: 0.1, notes: ["Durée 70-80 s : environ 21 scènes"], paid: true } }),
          { status: 409 },
        );
      }
      return new Response(JSON.stringify({ id: "j1", status: "running", events: [], command: [], label: "Nouveau script" }), { status: 200 });
    }
    return base(url, init);
  }) as typeof fetch;
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Réécrire en 70-80 s" }));
  expect(await screen.findByText(/Durée 70-80 s : environ 21 scènes/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /Confirmer|Continuer|Lancer|Oui/ }));
  await waitFor(() => expect(bodies).toHaveLength(2));
  expect(bodies[0]).toMatchObject({ action: "regenerate", step: "script", duration: [70, 80], confirmed: false });
  expect(bodies[1]).toMatchObject({ confirmed: true });
});

test("an intonation is chosen per scene: the price of the voice is said before anything is saved (#499)", async () => {
  current = detail("to_validate", {
    delivery_supported: true,
    deliveries: [
      { id: "neutral", label: "Neutre" },
      { id: "tense", label: "Tension" },
    ],
  });
  const base = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (String(url).endsWith("/script/check"))
      return new Response(
        JSON.stringify({ valid: true, problems: [], duration: null, voice: { silent: false, message: "La voix sera à refaire (≈ 0,13 $) : une intonation a changé." } }),
        { status: 200 },
      );
    return base(url, init);
  }) as typeof fetch;
  const user = userEvent.setup();
  open();
  const first = await screen.findByLabelText("Scène 1 du script");
  await user.selectOptions(within(first).getByRole("combobox"), "tense");
  expect(await screen.findByText(/La voix sera à refaire/)).toBeTruthy();
  expect(saves).toBe(0);
  await user.click(screen.getByRole("button", { name: "Changer" }));
  await waitFor(() => expect(saves).toBe(1));
});

test("« Construction » shows the four ideas with their scenes, and nothing for an older script (#502)", async () => {
  current = detail("to_validate", {
    plan: [{ label: "Preuve", sentence: "Un document de 1936 le montre.", scenes: [1], warning: "À vérifier." }],
  });
  open();
  const block = await screen.findByRole("region", { name: "Construction" });
  expect(within(block).getByText(/Un document de 1936/)).toBeTruthy();
  expect(within(block).getByRole("button", { name: "Scène 2" })).toBeTruthy();
  expect(within(block).getByText("À vérifier.")).toBeTruthy();
  cleanup();
  current = detail("to_validate");
  open();
  await screen.findByLabelText("Scène 1 du script");
  expect(screen.queryByRole("region", { name: "Construction" })).toBeNull();
});
