import { fireEvent, render, screen } from "@testing-library/react";
import type { RunCtx } from "../../shared/useRun";
import { FilmTile } from "../scenes/FilmTile";
import type { SceneView } from "../../api/client";
import { AssembleStage } from "./AssembleStage";

vi.mock("./AssemblyEffects", () => ({ AssemblyEffects: () => null }));

const archived = { index: 3, archive: { title: "Le pont" }, image: null, parts: [] } as unknown as SceneView;

function stage(detail: Record<string, unknown>) {
  const go = vi.fn(async () => undefined);
  const setFocusScene = vi.fn();
  const r = { detail: { id: "r", scenes: [archived], ...detail }, shows: () => true, go, setFocusScene, boardMode: true };
  render(<AssembleStage r={r as unknown as RunCtx} />);
  return { go };
}

describe("archive pictures at the assembly (#506)", () => {
  it("says which scene and when, and opens it", () => {
    const { go } = stage({ archive_uses: [{ scene: 3, times: "0:18 à 0:23" }], archive_enabled: true });
    expect(screen.getByRole("button", { name: "Ouvrir la scène 4, image d'archive" }).textContent).toContain("Archive");
    fireEvent.click(screen.getByRole("button", { name: "scène 4 (0:18 à 0:23)" }));
    expect(go).toHaveBeenCalledWith("keyframes");
  });

  it("says there is none only when the setting allows them", () => {
    stage({ archive_uses: [], archive_enabled: true });
    expect(screen.getByText(/Aucune image d'archive dans cette vidéo/)).toBeTruthy();
  });

  it("labels the thumbnail of the scene", () => {
    render(<FilmTile run="r" scene={archived} large={false} drawing={false} waiting={false} alerts={0} current={false} onOpen={vi.fn()} />);
    expect(screen.getByRole("button", { name: /image d'archive$/ }).textContent).toContain("Archive");
  });
});
