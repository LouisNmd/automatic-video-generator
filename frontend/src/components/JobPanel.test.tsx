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
    const job = { id: "j", label: "Dessins en calques", status: "failed", command: [], events: [report], error: { kind: "RuntimeError", message: "Arrêt après 4 dessins" } } as unknown as JobView;
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(job))) as unknown as typeof fetch;
    const opened: number[] = [];
    render(<JobPanel jobId="j" onOpenScene={(i) => opened.push(i)} />);
    expect(await screen.findByText(/31 dessins faits, 2 scènes avec un dessin refusé \(scènes 3, 7\) — arrêt anticipé/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Scène 7" }));
    expect(opened).toEqual([6]);
  });
});
