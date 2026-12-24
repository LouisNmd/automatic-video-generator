import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { RunDetail } from "../../api/client";
import { SceneStructure } from "./SceneStructure";

const detail = (structure: object) =>
  ({
    id: "run",
    scenes: [
      { index: 0, text: "Un.", shot: { frame: "a" } },
      { index: 1, text: "Deux.", shot: { frame: "" } },
    ],
    structure,
  }) as unknown as RunDetail;

const props = { busy: false, proposal: null, onPlan: vi.fn(), onChanged: vi.fn(), beforeSave: async () => true };

describe("SceneStructure", () => {
  it("says why nothing can change once images exist", () => {
    render(<SceneStructure {...props} detail={detail({ allowed: false, reason: "Des images existent déjà." })} />);
    expect(screen.getByText("Des images existent déjà.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Supprimer/ })).toBeNull();
  });

  it("offers what the server allows and asks for the plan of an empty scene", () => {
    const onPlan = vi.fn();
    const structure = {
      allowed: true,
      scenes: [{ delete: "La première scène est l'accroche." }, { delete: null, up: false, down: false }],
      beats: [["hook"], ["context"]],
    };
    render(<SceneStructure {...props} onPlan={onPlan} detail={detail(structure)} />);
    expect((screen.getByRole("button", { name: "Supprimer la scène 1" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Supprimer la scène 2" }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Écrire le plan avec Claude" }));
    expect(onPlan).toHaveBeenCalledWith(1);
  });
});
