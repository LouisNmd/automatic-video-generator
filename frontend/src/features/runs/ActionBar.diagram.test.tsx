import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { RunCtx } from "../../shared/useRun";
import { ActionBar } from "./ActionBar";

function bar(diagram: object | null) {
  const run = {
    current: "assemble",
    currentState: { stage: "assemble", status: "ready" },
    stages: [{ stage: "assemble", status: "ready", label: "Assemblage" }],
    busy: false,
    detail: { published: [] },
    runCost: null,
    canRun: true,
    inBoard: false,
    diagram,
    working: () => false,
    runStage: vi.fn(),
    prepareDiagram: vi.fn(),
  };
  render(<ActionBar r={run as unknown as RunCtx} />);
  return run;
}

const names = () => screen.getAllByRole("button").map((b) => b.textContent);
const notice = "3 scènes resteront sans schéma : 4, 7 et 12.";

describe("the bottom bar of a « schéma animé »", () => {
  it("is unchanged for a classic video", () => {
    bar(null);
    expect(names()).toEqual(["Assembler la vidéo · gratuit"]);
  });

  it("asks to prepare first, and says which scenes would have no diagram", () => {
    const run = bar({ state: "never", usd_high: 0.2, outdated: [0, 1], notice });
    expect(names()[1]).toMatch(/^Préparer le schéma · ~0,20/);
    expect(names()[0]).toBe("Assembler sans schéma · gratuit");
    expect(screen.getByText(notice)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Préparer/ }));
    expect(run.prepareDiagram).toHaveBeenCalled();
    expect(run.runStage).not.toHaveBeenCalled();
  });

  it("offers to update what changed", () => {
    bar({ state: "outdated", usd_high: 0.05, outdated: [1, 2], notice: "" });
    expect(names()[1]).toMatch(/^Mettre à jour le schéma \(2 scènes\) · ~0,05/);
    expect(names()[0]).toBe("Assembler la vidéo · gratuit");
  });

  it("only assembles once everything is up to date", () => {
    bar({ state: "ready", usd_high: 0, outdated: [], notice: "" });
    expect(names()).toEqual(["Assembler la vidéo · gratuit"]);
  });
});
