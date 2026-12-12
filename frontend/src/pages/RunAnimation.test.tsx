import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClipModelView, RunDetail, StageState } from "../api/client";
import { ConfirmProvider } from "../components/Confirm";
import { RunPage } from "./RunPage";

const stage = (name: string, label: string, status: StageState["status"]): StageState =>
  ({ stage: name, label, status, validated_at: null, detail: null, stale_reason: null, error: null }) as StageState;

const validated = (name: string, label: string) => stage(name, label, "validated");

const scene = (index: number, selected: boolean) => ({
  index,
  text: `Scène ${index + 1} dite.`,
  selected,
  clip: { status: "missing" },
  image: null,
  image_kind: "missing",
});

const models: ClipModelView[] = [
  { id: "magi-2", label: "MAGI-2", key: "WAVESPEED_API_KEY", key_set: true, default: true, provider: "wavespeed", min_duration: 4, max_duration: 8, price_per_second: 0.08, pricing_date: "d", pricing_source: "s" },
  { id: "wan-3.0", label: "Wan 3.0", key: "WAVESPEED_API_KEY", key_set: true, default: false, provider: "wavespeed", min_duration: 4, max_duration: 8, price_per_second: 0.05, pricing_date: "d", pricing_source: "s" },
] as ClipModelView[];

const detail = (stages: StageState[], selected: number[]): RunDetail =>
  ({
    id: "run1",
    topic: "Le roi",
    title: "Le roi",
    description: "d",
    hashtags: [],
    steps: {},
    stages,
    published: [],
    locked: false,
    version: "v1",
    created_at: "2026-12-08T10:00:00",
    cost_usd: null,
    duration: null,
    voice_engine: null,
    voice: null,
    final: null,
    caption: null,
    target_duration: [35, 50],
    cast: [],
    scenes: [scene(0, selected.includes(0)), scene(1, selected.includes(1))],
    factcheck: null,
    checklist: [],
    clips_estimate: null,
    missing: [],
    problems: [],
  }) as unknown as RunDetail;

const beforeClips = [
  validated("script", "Script"),
  validated("factcheck", "Vérification"),
  validated("voice", "Voix"),
  validated("cast", "Personnages"),
];
const tail = [stage("assemble", "Montage", "locked"), stage("publish", "Publication", "locked")];

let current: RunDetail;
let requests: { method: string; path: string; body: Record<string, unknown> | null }[];

const plan = (count: number) => ({
  action: "animate",
  items: count ? [{ step: "clips", label: "Clips", count, usd_low: 0.8 * count, usd_high: 0.8 * count }] : [],
  usd_low: 0.8 * count,
  usd_high: 0.8 * count,
  notes: [],
  paid: count > 0,
});

function fakeFetch() {
  requests = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    const method = init?.method ?? "GET";
    if (path.startsWith("/api/jobs")) return new Response("[]", { status: 200 });
    if (path === "/api/clips/models") return new Response(JSON.stringify(models), { status: 200 });
    if (path.endsWith("/plan")) return new Response(JSON.stringify(plan((current.scenes ?? []).filter((s) => s.selected).length)), { status: 200 });
    requests.push({ method, path, body });
    if (path.endsWith("/clips/selection") && method === "PUT") {
      const chosen = (body?.scenes as number[] | null) ?? [0, 1];
      current = detail(current.stages ?? [], chosen);
      return new Response(JSON.stringify(plan(chosen.length)), { status: 200 });
    }
    if (path.endsWith("/stages/clips/run") && method === "POST") {
      if (!body?.confirmed) return new Response(JSON.stringify({ detail: "Action payante", plan: plan(2) }), { status: 409 });
      return new Response(JSON.stringify({ id: "job1", status: "running", events: [], command: [] }), { status: 200 });
    }
    if (path.endsWith("/validate") && method === "POST") return new Response(JSON.stringify({ stages: current.stages, job: null }), { status: 200 });
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
}

const show = (stageName: string) =>
  render(
    <ConfirmProvider>
      <RunPage id="run1" stage={stageName} />
    </ConfirmProvider>,
  );

afterEach(() => cleanup());
beforeEach(() => {
  window.localStorage.clear();
  window.location.hash = "";
});

test("validating the key frames only opens the animation: no cost, no confirmation, no scene chosen", async () => {
  current = detail([...beforeClips, stage("keyframes", "Images clés", "to_validate"), stage("clips", "Animation", "locked"), ...tail], []);
  fakeFetch();
  show("keyframes");
  const button = await screen.findByRole("button", { name: "Valider et choisir les scènes à animer" });
  expect(button.textContent).not.toContain("$");
  await userEvent.click(button);
  await waitFor(() => expect(requests.some((r) => r.path.endsWith("/stages/keyframes/validate"))).toBe(true));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(requests.find((r) => r.path.endsWith("/stages/keyframes/validate"))?.body).toMatchObject({ continue: true });
});

test("the animation stage opens with every scene unticked and offers to continue without animation", async () => {
  current = detail([...beforeClips, validated("keyframes", "Images clés"), stage("clips", "Animation", "to_validate"), ...tail], []);
  fakeFetch();
  show("clips");
  await screen.findAllByRole("heading", { name: "Scènes" });
  const boxes = screen.getAllByRole("checkbox") as HTMLInputElement[];
  expect(boxes.length).toBeGreaterThanOrEqual(2);
  expect(boxes.every((box) => !box.checked)).toBe(true);
  expect(screen.queryByRole("button", { name: /Animer \d+ scènes? · ~/ })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Continuer sans animation et passer au montage" }));
  await waitFor(() => expect(requests.some((r) => r.path.endsWith("/stages/clips/validate"))).toBe(true));
  expect(requests.find((r) => r.path.endsWith("/stages/clips/validate"))?.body).toMatchObject({ continue: true });
});

test("ticking scenes shows « Animer N scènes · ~X $ » and the confirmation carries the chosen model", async () => {
  current = detail([...beforeClips, validated("keyframes", "Images clés"), stage("clips", "Animation", "ready"), ...tail], []);
  fakeFetch();
  show("clips");
  await screen.findAllByRole("heading", { name: "Scènes" });
  await userEvent.selectOptions(await screen.findByRole("combobox"), "wan-3.0");
  const boxes = screen.getAllByRole("checkbox");
  await userEvent.click(boxes[0]);
  await waitFor(() => expect((screen.getAllByRole("checkbox")[0] as HTMLInputElement).checked).toBe(true));
  await userEvent.click(screen.getAllByRole("checkbox")[1]);
  const animate = await screen.findByRole("button", { name: /Animer 2 scènes · ~1,60 \$/ });
  await userEvent.click(animate);
  await screen.findByRole("dialog");
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  await waitFor(() => expect(requests.filter((r) => r.path.endsWith("/stages/clips/run"))).toHaveLength(2));
  const sent = requests.filter((r) => r.path.endsWith("/stages/clips/run"));
  expect(sent[0].body).toMatchObject({ model: "wan-3.0", confirmed: false });
  expect(sent[1].body).toMatchObject({ model: "wan-3.0", confirmed: true });
});

test("a hook clip that hardly moves is flagged, without blocking anything", async () => {
  current = detail([...beforeClips, validated("keyframes", "Images clés"), stage("clips", "Animation", "to_validate"), ...tail], []);
  const hook = current.scenes?.[0] as unknown as { clip: Record<string, unknown> };
  hook.clip = { status: "done", media: { path: "clips/scene_00.mp4", version: "1" }, warning: "Le clip du hook bouge à peine dans sa première seconde." };
  fakeFetch();
  show("clips");
  expect(await screen.findByText(/bouge à peine dans sa première seconde/)).toBeTruthy();
  expect(screen.getAllByRole("checkbox").length).toBeGreaterThanOrEqual(2);
});
