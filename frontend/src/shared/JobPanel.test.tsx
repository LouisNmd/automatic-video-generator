import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { JobView } from "../api/client";
import { JobPanel, layersSentence, summarise } from "./JobPanel";

afterEach(cleanup);

const report = { type: "layers_report", drawn: 31, reused: 0, refused_scenes: [3, 7], failed_scenes: [], skipped: 5, skipped_scenes: [9], tripped: true };

describe("Rapport d'une tâche de dessin", () => {
  it("says what was done, which scenes to take up again and the early stop", () => {
    const text = layersSentence({ drawn: 31, reused: 0, refused_scenes: [3, 7], failed_scenes: [], skipped: 5, skipped_scenes: [], tripped: true });
    expect(text).toBe("31 dessins faits, 2 scènes avec un dessin refusé (scènes 3, 7) — arrêt anticipé après 4 refus, 5 dessins non lancés");
    expect(layersSentence({ drawn: 1, reused: 0, refused_scenes: [], failed_scenes: [], skipped: 0, skipped_scenes: [], tripped: false })).toBe("1 dessin fait");
  });

  it("reads the report from the events, not from the error text", () => {
    expect(summarise([{ type: "progress", step: "visuals", detail: "dessin 3 / 9" }, report]).layers?.refused_scenes).toEqual([3, 7]);
  });

  it("shows the sentence once the task ended and opens a scene on click", async () => {
    const job = { id: "j", label: "Dessin des images", status: "failed", command: [], events: [report], error: { kind: "RuntimeError", message: "Arrêt après 4 dessins" } } as unknown as JobView;
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    const opened: number[] = [];
    render(<JobPanel jobId="j" onOpenScene={(i) => opened.push(i)} />);
    expect(await screen.findByText(/31 dessins faits, 2 scènes avec un dessin refusé \(scènes 3, 7\) — arrêt anticipé/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Scène 7" }));
    expect(opened).toEqual([6]);
  });
});

const running = (events: unknown[], extra: Record<string, unknown> = {}): JobView =>
  ({ id: "j", label: "Écrire le script", status: "running", started_at: new Date(Date.now() - 65_000).toISOString(), command: [], events, ...extra }) as unknown as JobView;

describe("Bandeau de tâche (#229)", () => {
  it("reads the stable phase of the step and a real count, never a percentage", () => {
    const s = summarise([
      { type: "progress", step: "script", detail: "Écriture du script", phase: "writing" },
      { type: "progress", step: "visuals", detail: "dessin 4 / 13" },
    ]);
    expect(s.phase).toBeUndefined(); // the last progress has none: the phase is the last one said
    expect(s.count).toEqual({ done: 4, total: 13 });
    expect(summarise([{ type: "progress", step: "script", detail: "Relecture", phase: "review" }]).phase).toBe("review");
    expect(summarise([{ type: "progress", step: "voice", detail: "Prise ElevenLabs en cours" }]).count).toBeUndefined();
  });

  it("shows « 4 sur 13 » with a bar that carries the real count", async () => {
    const job = running([{ type: "progress", step: "visuals", detail: "dessin 4 / 13" }]);
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    render(<JobPanel jobId="j" />);
    expect(await screen.findByText(/4 sur 13/)).toBeTruthy();
    const bar = screen.getByRole("progressbar");
    expect(bar.getAttribute("aria-valuenow")).toBe("4");
    expect(bar.getAttribute("aria-valuemax")).toBe("13");
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("without a count it draws no bar, and the elapsed time restarts from the server's start date after a reload", async () => {
    const job = running([{ type: "step", step: "voice", status: "started" }]);
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    render(<JobPanel jobId="j" />);
    await screen.findByRole("button", { name: "Arrêter" });
    expect(screen.queryByRole("progressbar")).toBeNull();
    // 65 s have passed since started_at: « 1 min 05 s », read from the job, not from the page's own clock.
    expect(screen.getByText(/1 min 0[5-9] s/).getAttribute("aria-hidden")).toBe("true"); // never announced each second
  });

  it("keeps the stop-following explanation for clips already paid, the steps and the log folded", async () => {
    const job = running([{ type: "step", step: "clips", status: "started" }]);
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    render(<JobPanel jobId="j" />);
    expect(await screen.findByRole("button", { name: "Arrêter le suivi" })).toBeTruthy();
    expect(screen.getByText(/continuent chez le fournisseur/)).toBeTruthy();
    expect(screen.getByText("Détail de la tâche").closest("details")?.hasAttribute("open")).toBe(false);
  });

  it("a failure replaces the animation by the reason and « Réessayer »", async () => {
    const job = running([], { status: "failed", error: { kind: "RuntimeError", message: "Le fournisseur a refusé" } });
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    const resumed: boolean[] = [];
    render(<JobPanel jobId="j" onResume={(accept) => resumed.push(accept)} />);
    expect(await screen.findByText("Le fournisseur a refusé")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Arrêter" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(resumed).toEqual([false]);
  });

  it("tells the stages what it is doing", async () => {
    const job = running([
      { type: "step", step: "script", status: "started" },
      { type: "progress", step: "script", detail: "Relecture", phase: "review" },
    ]);
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    const seen: unknown[] = [];
    render(<JobPanel jobId="j" onInfo={(info) => seen.push(info)} />);
    await screen.findByRole("button", { name: "Arrêter" });
    expect(seen.at(-1)).toMatchObject({ running: true, active: ["script"], phase: "review" });
  });
});

it("draws one bar from the fraction and ignores the count of the sentence (#526)", () => {
  const events = [{ type: "progress", step: "hook", detail: "Comparaison : 14 sur 30", phase: "ranking", fraction: 0.867 }];
  const summary = summarise(events as never);
  expect(summary.fraction).toBe(0.867);
  expect(summary.count).toBeUndefined();
  expect(summarise([{ type: "progress", step: "visuals", detail: "dessin 4 / 13" }] as never).count).toEqual({ done: 4, total: 13 });
});
