import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail, StageState } from "../api/client";
import { ConfirmProvider } from "../components/Confirm";
import { RunPage } from "./RunPage";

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
    checklist: [],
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
  const first = await screen.findByLabelText("Scène 0 du script");
  expect(within(first).getByText(/Le roi mange un sandwich/)).toBeTruthy();
  expect(first.textContent).not.toContain("[sighs]");
  expect(within(first).getByText("Accroche")).toBeTruthy();
  expect(within(first).getByText("Le roi est mort en 1700.")).toBeTruthy();
  expect(within(first).getByText(/Avec : Le roi/)).toBeTruthy();
  expect(within(screen.getByLabelText("Scène 1 du script")).getByText("Retournement")).toBeTruthy();
  expect(screen.getAllByText("personne réelle").length).toBeGreaterThan(0);
  expect(screen.getAllByText(/Une couronne dorée/).length).toBeGreaterThan(0);
});

test("the header gives the estimated duration, the words, the target and the engine's warnings", async () => {
  current = detail("to_validate");
  open();
  expect(await screen.findByText(/~42 s · 18 mots \(cible 35-50 s\)/)).toBeTruthy();
  expect(within(screen.getByLabelText("Avertissements sur le script")).getByText("Le hook fait 14 mots (12 maximum).")).toBeTruthy();
  expect(within(screen.getByLabelText("Scène 0 du script")).getByText("15 mots : trop long")).toBeTruthy();
});

test("a scene over the limit is marked, and the plan is folded by default", async () => {
  current = detail("to_validate");
  open();
  const first = await screen.findByLabelText("Scène 0 du script");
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
  expect(screen.getByLabelText("Scène 0 du script")).toBeTruthy();
});

test("the button opens the editor in place of the reading, and saving comes back to the reading", async () => {
  current = detail("to_validate");
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Modifier le script" }));
  expect(screen.queryByLabelText("Scène 0 du script")).toBeNull();
  await userEvent.click(await screen.findByRole("button", { name: "Enregistrer les textes" }));
  await waitFor(() => expect(saves).toBe(1));
  expect(await screen.findByLabelText("Scène 0 du script")).toBeTruthy();
});
