import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClipModelView, RunDetail, StageState } from "../api/client";
import { ConfirmProvider } from "../components/Confirm";
import { RunPage } from "./RunPage";

const stage = (name: string, label: string, status: StageState["status"], extra: Partial<StageState> = {}): StageState =>
  ({ stage: name, label, status, validated_at: null, detail: null, stale_reason: null, error: null, ...extra }) as StageState;

const baseStages: StageState[] = [
  stage("script", "Script", "to_validate"),
  stage("factcheck", "Vérification", "locked"),
  stage("voice", "Voix", "locked"),
  stage("cast", "Personnages", "locked"),
  stage("keyframes", "Images clés", "locked"),
  stage("clips", "Animation", "locked"),
  stage("assemble", "Montage", "locked"),
  stage("publish", "Publication", "locked"),
];

const detail = (stages: StageState[], extra: Partial<RunDetail> = {}): RunDetail =>
  ({
    id: "20261208_roi",
    topic: "Le roi",
    title: "Le roi 👑",
    description: "d",
    hashtags: [],
    steps: {},
    stages,
    published: [],
    locked: false,
    cost_usd: null,
    version: "v1",
    duration: null,
    target_duration: [35, 50],
    voice_engine: null,
    voice: null,
    final: null,
    caption: null,
    cast: [],
    scenes: [],
    factcheck: null,
    checklist: [],
    clips_estimate: null,
    missing: [],
    problems: [],
    ...extra,
  }) as RunDetail;

const models: ClipModelView[] = [];

let current: RunDetail;
let bodies: Record<string, unknown>[];
let saves = 0;
let launched: string[];

/** Fake engine: the next stage is paid when ``paidStage`` says so; validation answers like the server does. */
function fakeFetch(paidStages: string[] = []) {
  bodies = [];
  saves = 0;
  launched = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const target = new URL(String(url), "http://localhost");
    const path = target.pathname;
    if (path.startsWith("/api/jobs")) return new Response("[]", { status: 200 });
    if (path === "/api/clips/models") return new Response(JSON.stringify(models), { status: 200 });
    if (path.endsWith("/stats")) return new Response(JSON.stringify({ measured: [], platforms: [], posts: [] }), { status: 200 });
    if (path === "/api/music") return new Response("[]", { status: 200 });
    if (path.endsWith("/assembly") && !init?.method) {
      return new Response(JSON.stringify({ flash_scenes: [], sfx: null, sfx_default: true, music: null, music_default: "none", warnings: [], turn_scene: null, scenes: 0 }), { status: 200 });
    }
    const started = path.match(/\/stages\/([a-z]+)\/run$/);
    if (started && init?.method === "POST") {
      launched.push(started[1]);
      return new Response(JSON.stringify({ id: "j1", status: "running", label: "x", command: [started[1]], run: "20261208_roi", events: [] }), { status: 200 });
    }
    if (path.endsWith("/plan")) {
      const planned = target.searchParams.get("stage") ?? "";
      const usd = paidStages.includes(planned) ? 0.06 : 0;
      return new Response(
        JSON.stringify({ action: `stage ${planned}`, items: usd ? [{ step: planned, label: "Voix", count: 0, usd_low: usd, usd_high: usd }] : [], usd_low: usd, usd_high: usd, notes: [], paid: usd > 0 }),
        { status: 200 },
      );
    }
    if (path.endsWith("/script/check")) {
      return new Response(JSON.stringify({ valid: true, problems: [], duration: null, error: null }), { status: 200 });
    }
    if (path.endsWith("/script") && init?.method === "PUT") {
      saves += 1;
      return new Response(JSON.stringify({ check: { valid: true, problems: [], duration: null, error: null }, plan: { action: "resume", items: [], usd_low: 0, usd_high: 0, notes: [], paid: false } }), {
        status: 200,
      });
    }
    const validate = path.match(/\/stages\/([a-z]+)\/validate$/);
    if (validate && init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      bodies.push(body);
      const order = ["script", "factcheck", "voice", "cast", "keyframes", "clips", "assemble", "publish"];
      const nextName = order[order.indexOf(validate[1]) + 1];
      if (body.continue && nextName && paidStages.includes(nextName) && !body.confirmed) {
        const usd = 0.06;
        return new Response(
          JSON.stringify({ detail: "Action payante : confirmez le coût estimé.", plan: { action: "stage", items: [{ step: nextName, label: "Voix", count: 0, usd_low: usd, usd_high: usd }], usd_low: usd, usd_high: usd, notes: [], paid: true } }),
          { status: 409 },
        );
      }
      return new Response(JSON.stringify({ stages: current.stages, job: null }), { status: 200 });
    }
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
}

const panelOf = (heading: string) => screen.getByRole("heading", { name: heading }).closest("section") as HTMLElement;

beforeEach(() => {
  window.localStorage.clear();
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
});

test("the stepper shows the eight stages, locked ones cannot be opened, and the stage shown is marked", async () => {
  current = detail(baseStages);
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  const stepper = await screen.findByRole("list", { name: "Étapes de la vidéo" });
  expect(within(stepper).getAllByRole("button")).toHaveLength(8);
  expect(screen.getByRole("button", { name: "1. Script : à valider" }).getAttribute("aria-current")).toBe("step");
  expect((screen.getByRole("button", { name: "3. Voix : verrouillée" }) as HTMLButtonElement).disabled).toBe(true);
  // Only the stage shown is mounted (#225): the others are not in the page at all.
  expect(screen.queryByRole("heading", { name: "Voix" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Personnages" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Vidéo finale" })).toBeNull();
  expect(panelOf("Script")).toBeTruthy();
});

test("clicking a stage opens its panel and the address keeps the stage", async () => {
  current = detail(
    [{ ...baseStages[0], status: "validated" as const }, stage("factcheck", "Vérification", "to_validate"), ...baseStages.slice(2)],
    { factcheck: { checks: [], accepted_by_user: false, outdated: false, false_count: 0, doubtful_count: 0 } as unknown as RunDetail["factcheck"] },
  );
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await screen.findByRole("list", { name: "Étapes de la vidéo" });
  await userEvent.click(screen.getByRole("button", { name: "2. Vérification : à valider" }));
  expect(panelOf("Vérification des faits")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Script" })).toBeNull();
  expect(window.location.hash).toBe("#/run/20261208_roi/factcheck");
});

test("« Valider et continuer » asks to confirm the paid next stage, then starts it and moves on", async () => {
  current = detail(baseStages.map((s) => (s.stage === "script" ? { ...s, status: "to_validate" as const } : s)));
  fakeFetch(["factcheck"]);
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  const button = await screen.findByRole("button", { name: /Valider et continuer/ });
  await userEvent.click(button);
  const dialog = await screen.findByRole("dialog", { name: "Valider « Script » et lancer « Vérification »" });
  expect(dialog.textContent).toContain("0,06 $");
  expect(bodies).toEqual([{ continue: true, accept_factcheck: false, model: null, confirmed: false }]);
  await userEvent.click(within(dialog).getByRole("button", { name: "Confirmer" }));
  await waitFor(() => expect(bodies).toHaveLength(2));
  expect(bodies[1]).toEqual({ continue: true, accept_factcheck: false, model: null, confirmed: true });
  // The stage moved on: the next one is the one shown (the fake server keeps the other statuses as they were).
  await waitFor(() => expect(screen.getByRole("button", { name: /^2\. Vérification/ }).getAttribute("aria-current")).toBe("step"));
});

test("cancelling the cost of the next stage validates nothing", async () => {
  current = detail(baseStages.map((s) => (s.stage === "script" ? { ...s, status: "to_validate" as const } : s)));
  fakeFetch(["factcheck"]);
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: /Valider et continuer/ }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Annuler" }));
  expect(bodies).toHaveLength(1);
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a stale stage says why it must be checked again, and can be made again", async () => {
  current = detail(
    baseStages.map((s) =>
      s.stage === "script"
        ? { ...s, status: "validated" as const }
        : s.stage === "voice"
          ? stage("voice", "Voix", "stale", { stale_reason: "le texte a changé : toute la voix est à refaire" })
          : s,
    ),
  );
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "3. Voix : à revalider" }));
  expect(screen.getByText(/le texte a changé : toute la voix est à refaire/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Relancer" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /Valider et continuer/ })).toBeTruthy();
});

test("with false claims, the fact-check can be kept as it is, sending accept_factcheck", async () => {
  current = detail(
    baseStages.map((s) => (s.stage === "script" ? { ...s, status: "validated" as const } : s.stage === "factcheck" ? { ...s, status: "to_validate" as const } : s)),
    {
      factcheck: {
        checks: [],
        accepted_by_user: false,
        outdated: false,
        false_count: 1,
        doubtful_count: 0,
      } as unknown as RunDetail["factcheck"],
    },
  );
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "2. Vérification : à valider" }));
  expect(screen.getByRole("button", { name: "Corriger le script" })).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Maintenir le texte et continuer" }));
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0]).toMatchObject({ accept_factcheck: true, confirmed: false });
});

const withStatuses = (statuses: Record<string, StageState["status"]>): StageState[] =>
  baseStages.map((s) => ({ ...s, status: statuses[s.stage] ?? s.status }));

test("the run opens on the first stage not validated yet, and the address wins when it names a stage", async () => {
  current = detail(withStatuses({ script: "validated", factcheck: "validated", voice: "to_validate" }));
  fakeFetch();
  const first = render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await screen.findByRole("list", { name: "Étapes de la vidéo" });
  expect(screen.getByRole("button", { name: "3. Voix : à valider" }).getAttribute("aria-current")).toBe("step");
  first.unmount();

  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="factcheck" />
    </ConfirmProvider>,
  );
  await screen.findByRole("list", { name: "Étapes de la vidéo" });
  expect(screen.getByRole("button", { name: "2. Vérification : validée" }).getAttribute("aria-current")).toBe("step");
});

test("a validated stage says that changing it will make the next ones to be checked again", async () => {
  current = detail(withStatuses({ script: "validated", factcheck: "to_validate" }));
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="script" />
    </ConfirmProvider>,
  );
  expect(await screen.findByText(/Cette étape est validée\. Si vous la modifiez/)).toBeTruthy();
});

async function openTextsEditor() {
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  return screen.findByRole("button", { name: "Enregistrer les textes" });
}

test("saving a change to a validated stage asks first when a later stage is validated", async () => {
  current = detail(withStatuses({ script: "validated", factcheck: "validated", voice: "to_validate" }));
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="script" />
    </ConfirmProvider>,
  );
  const save = await openTextsEditor();
  await userEvent.click(save);
  const dialog = await screen.findByRole("dialog", { name: "Enregistrer ?" });
  expect(dialog.textContent).toContain("passeront à revalider");
  await userEvent.click(within(dialog).getByRole("button", { name: "Annuler" }));
  expect(saves).toBe(0);

  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les textes" }));
  await userEvent.click(within(await screen.findByRole("dialog", { name: "Enregistrer ?" })).getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(saves).toBe(1));
});

test("saving needs no question when no later stage is validated, or when the stage is not validated", async () => {
  current = detail(withStatuses({ script: "validated", factcheck: "to_validate" }));
  fakeFetch();
  const first = render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="script" />
    </ConfirmProvider>,
  );
  await userEvent.click(await openTextsEditor());
  await waitFor(() => expect(saves).toBe(1));
  expect(screen.queryByRole("dialog")).toBeNull();
  first.unmount();

  current = detail(withStatuses({ script: "to_validate" }));
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" stage="script" />
    </ConfirmProvider>,
  );
  await userEvent.click(await openTextsEditor());
  await waitFor(() => expect(saves).toBe(1));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("the key frames stage links to the texts of a scene, which opens the script stage", async () => {
  current = detail(withStatuses({ script: "validated", factcheck: "validated", voice: "validated", cast: "validated", keyframes: "to_validate" }), {
    scenes: [{ index: 0, text: "Une phrase.", shot: { frame: "f", motion: "m", camera: "wide", light: "day", characters: [] } }] as unknown as RunDetail["scenes"],
  });
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Modifier les textes de cette scène" }));
  expect(screen.getByRole("button", { name: "1. Script : validée" }).getAttribute("aria-current")).toBe("step");
  expect(await screen.findByRole("button", { name: "Enregistrer les textes" })).toBeTruthy();
});

test("the montage opens without starting anything: the choices come first, then « Assembler la vidéo » (#157)", async () => {
  const validated = baseStages.map((s) =>
    s.stage === "assemble" ? { ...s, status: "ready" as const } : s.stage === "publish" ? s : { ...s, status: "validated" as const },
  );
  current = detail(validated);
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  const assemble = await screen.findByRole("button", { name: "Assembler la vidéo" });
  expect(await screen.findByText(/Choisissez la musique, les flashs et les sons, puis assemblez la vidéo\. Rien n'est payant\./)).toBeTruthy();
  expect(await screen.findByText(/Musique utilisée si vous ne changez rien : aucune musique\./)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Lancer" })).toBeNull();
  expect(launched).toEqual([]);
  expect(bodies).toEqual([]);
  await userEvent.click(assemble);
  await waitFor(() => expect(launched).toEqual(["assemble"]));
});

test("a failed or stale montage offers « Réassembler », and a video already made hides the intro (#157)", async () => {
  const stages = baseStages.map((s) =>
    s.stage === "assemble" ? stage("assemble", "Montage", "stale", { stale_reason: "la musique a changé" }) : s.stage === "publish" ? s : { ...s, status: "validated" as const },
  );
  current = detail(stages, { final: { path: "final.mp4", version: "v1" } });
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  expect(await screen.findByRole("button", { name: "Réassembler" })).toBeTruthy();
  expect(screen.queryByText(/Choisissez la musique, les flashs et les sons/)).toBeNull();
});

test("leaving the script stage with the texts editor open asks first, and cancelling keeps the editor (#225)", async () => {
  current = detail([{ ...baseStages[0], status: "to_validate" as const }, stage("factcheck", "Vérification", "ready"), ...baseStages.slice(2)]);
  fakeFetch();
  render(
    <ConfirmProvider>
      <RunPage id="20261208_roi" />
    </ConfirmProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  await userEvent.click(screen.getByRole("button", { name: /^2\. Vérification/ }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/Quitter sans enregistrer/)).toBeTruthy();
  await userEvent.click(within(dialog).getByRole("button", { name: "Annuler" }));
  expect(screen.getByRole("button", { name: /^1\. Script/ }).getAttribute("aria-current")).toBe("step");
  expect(screen.getByRole("heading", { name: "Script" })).toBeTruthy();
});
