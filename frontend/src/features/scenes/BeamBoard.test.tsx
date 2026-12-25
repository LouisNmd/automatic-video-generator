import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { BeamBoard, type Beam } from "./BeamBoard";

function Harness(props: { beam: Beam; onSave: () => void }) {
  const [placing, setPlacing] = useState(false);
  return <BeamBoard number={3} url="/a.png" disabled={false} placing={placing} onPlacing={setPlacing} {...props} />;
}

const PLACED = { x1: 0.7, y1: 0.2, x2: 0.1, y2: 0.4, half: 0.04 };

function show(beam: Beam) {
  const onSave = vi.fn();
  const view = render(<Harness beam={beam} onSave={onSave} />);
  /** The image is only there once the placing was asked for (#482). */
  const open = () => {
    fireEvent.click(screen.getByRole("button", { name: /^(Placer|Replacer) le faisceau$/ }));
    const picture = screen.getByTestId("beam-picture");
    // A picture shown small and away from the corner of the page.
    picture.getBoundingClientRect = () => ({ left: 100, top: 50, width: 200, height: 400 }) as DOMRect;
    return picture;
  };
  return { onSave, open, view };
}

describe("BeamBoard", () => {
  it("places the beam in two clicks, in shares of the picture", () => {
    const { onSave, open } = show({ layer: "l", source: "none", shapes: [] });
    expect(screen.getByText("Aucun faisceau trouvé.")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
    const picture = open();
    fireEvent.click(picture, { clientX: 240, clientY: 130 });
    expect(screen.getByRole("status").textContent).toContain("là où la lumière arrive");
    fireEvent.click(picture, { clientX: 120, clientY: 210 });
    expect(onSave).toHaveBeenCalledWith({ x1: 0.7, y1: 0.2, x2: 0.1, y2: 0.4, half: 0.05 });
    fireEvent.click(screen.getByRole("button", { name: "Terminé" }));
    expect(screen.queryByTestId("beam-picture")).toBeNull();
  });

  it("draws the placed beam, changes its width and goes back to the detection", () => {
    const { onSave, open, view } = show({ layer: "l", source: "placed", shapes: [PLACED] });
    expect(screen.getByText("Faisceau placé à la main.")).toBeTruthy();
    open();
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
    expect(screen.getByText(/après le prochain aperçu/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Revenir à la détection" })).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
  });
});
