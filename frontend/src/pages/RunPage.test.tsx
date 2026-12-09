import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail } from "../api/client";
import { pageFromHash } from "../App";
import { ConfirmProvider } from "../components/Confirm";
import { RunPage } from "./RunPage";

const detail: RunDetail = {
  id: "20261208_roi",
  topic: "Le roi",
  created_at: "2026-12-08T10:00:00",
  title: "Le roi 👑",
  description: "d",
  hashtags: ["h"],
  steps: { voice: { status: "done", detail: "edge-tts, 6.0s" }, visuals: { status: "failed", error: "refusé" } },
  published: [],
  locked: false,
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
      shot: { action: "the king eats", camera: "static", light: "firelight", characters: ["roi"] },
      claims: [],
      image: { path: "visuals/scene_00.png", version: "b" },
      image_kind: "manual",
      selected: true,
      prompt: "a prompt",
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

beforeEach(() => {
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (String(url).startsWith("/api/jobs")) return new Response("[]", { status: 200 });
    if (init?.method === "POST")
      return new Response(
        JSON.stringify({
          detail: "Action payante",
          plan: { action: "regenerate voice", items: [{ step: "voice", label: "Voix : toute la prise (812 caractères)", count: 0, usd_low: 0.065, usd_high: 0.065 }], usd_low: 0.065, usd_high: 0.065, notes: [], paid: true },
        }),
        { status: 409 },
      );
    return new Response(JSON.stringify(detail), { status: 200 });
  }) as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
  window.localStorage.clear();
});

test("the run page shows every part of the run, with states and problems in sight", async () => {
  render(<RunPage id="20261208_roi" />);
  expect(await screen.findByRole("heading", { name: "Le roi 👑" })).toBeTruthy();
  expect(screen.getByText(/voix de secours edge-tts/)).toBeTruthy();
  expect(screen.getByText("Images : refusé")).toBeTruthy();
  expect(screen.getByText("FAUX")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Archives" })).toBeTruthy();
  expect(screen.getByText("déposée à la main")).toBeTruthy();
  expect(screen.getByText("Pas encore dessiné")).toBeTruthy();
  expect(screen.getByText("clip en cours chez le fournisseur")).toBeTruthy();
  expect(screen.getByText(/Accroche/)).toBeTruthy();
  expect(screen.getByText("6.0 s").className).toBe("error"); // far below the 35-50 s target
  const image = screen.getByAltText("Image clé de la scène 0");
  expect(image.getAttribute("src")).toBe("/api/runs/20261208_roi/files/visuals/scene_00.png?v=b");
});

test("clicking a scene plays it from its start and highlights the word heard", async () => {
  render(<RunPage id="20261208_roi" />);
  await screen.findByRole("heading", { name: "Le roi 👑" });
  const words = screen.getByLabelText("Texte lu").querySelectorAll(".word");
  expect(words).toHaveLength(3);
  await act(async () => {
    (words[1] as HTMLElement).click();
  });
  await waitFor(() => expect(words[1].className).toContain("word-active"));
  expect(words[0].className).toContain("word-past");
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
