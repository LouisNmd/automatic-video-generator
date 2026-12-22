import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BeamBoard, type Beam } from "./BeamBoard";

const PLACED = { x1: 0.7, y1: 0.2, x2: 0.1, y2: 0.4, half: 0.04 };

function show(beam: Beam) {
  const onSave = vi.fn();
  const view = render(<BeamBoard number={3} url="/a.png" beam={beam} disabled={false} onSave={onSave} />);
  const picture = screen.getByTestId("beam-picture");
  // A picture shown small and away from the corner of the page.
  picture.getBoundingClientRect = () => ({ left: 100, top: 50, width: 200, height: 400 }) as DOMRect;
  return { onSave, picture, view };
}

describe("BeamBoard", () => {
  it("places the beam in two clicks, in shares of the picture", () => {
    const { onSave, picture } = show({ layer: "l", source: "none", shapes: [] });
    expect(screen.getByRole("status").textContent).toBe("Aucun faisceau trouvé.");
    fireEvent.click(picture, { clientX: 240, clientY: 130 });
    expect(onSave).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Placer le faisceau" }));
    fireEvent.click(picture, { clientX: 240, clientY: 130 });
    expect(screen.getByRole("status").textContent).toContain("là où la lumière arrive");
    fireEvent.click(picture, { clientX: 120, clientY: 210 });
    expect(onSave).toHaveBeenCalledWith({ x1: 0.7, y1: 0.2, x2: 0.1, y2: 0.4, half: 0.05 });
  });

  it("draws the placed beam, changes its width and goes back to the detection", () => {
    const { onSave, view } = show({ layer: "l", source: "placed", shapes: [PLACED] });
    expect(screen.getByText("Faisceau placé à la main.")).toBeTruthy();
    expect(view.container.querySelectorAll("polygon")).toHaveLength(1);
    const slider = screen.getByRole("slider");
    fireEvent.change(slider, { target: { value: "20" } });
    fireEvent.pointerUp(slider);
    expect(onSave).toHaveBeenLastCalledWith({ ...PLACED, half: 0.1 });
    fireEvent.click(screen.getByRole("button", { name: "Revenir à la détection" }));
    expect(onSave).toHaveBeenLastCalledWith(null);
  });

  it("says when nothing is known yet, and offers no way back without a placement", () => {
    show({ layer: "l", source: "unknown", shapes: [] });
    expect(screen.getByRole("status").textContent).toContain("après le prochain aperçu");
    expect(screen.queryByRole("button", { name: "Revenir à la détection" })).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
  });
});
