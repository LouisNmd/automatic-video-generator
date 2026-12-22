import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Effects, type Effect } from "./Effects";

const effect = (id: string, label: string, extra: Partial<Effect> = {}): Effect => ({
  id,
  label,
  group: "Ajoutés à l'image",
  checked: false,
  automatic: false,
  available: true,
  ...extra,
});

const LIST = [
  effect("dust", "Poussière", { checked: true }),
  effect("snow", "Neige", { checked: true }),
  effect("rain", "Pluie"),
  effect("water", "Eau", { group: "Animent ce qui est dessiné", available: false, reason: "Pas d'eau trouvée." }),
];

function show(extra: Partial<Parameters<typeof Effects>[0]> = {}) {
  const onChange = vi.fn();
  render(
    <Effects number={2} effects={LIST} manual={false} known intensity={100} warning={null} disabled={false} onChange={onChange} {...extra} />,
  );
  return onChange;
}

describe("Effects", () => {
  it("sends the whole list, and ticking the rain unticks the snow", () => {
    const onChange = show();
    fireEvent.click(screen.getByLabelText("Pluie"));
    expect(onChange).toHaveBeenCalledWith({ effects: ["dust", "rain"] });
  });

  it("greys an effect the drawing cannot play and says why", () => {
    show();
    const water = screen.getByLabelText("Eau");
    expect((water as HTMLInputElement).disabled).toBe(true);
    expect(document.getElementById(water.getAttribute("aria-describedby") ?? "")?.textContent).toBe("Pas d'eau trouvée.");
  });

  it("saves the intensity once, on release, and says the value", () => {
    const onChange = show();
    const slider = screen.getByRole("slider");
    fireEvent.change(slider, { target: { value: "125" } });
    fireEvent.change(slider, { target: { value: "150" } });
    expect(onChange).not.toHaveBeenCalled();
    expect(slider.getAttribute("aria-valuetext")).toBe("150 %, marqué");
    fireEvent.pointerUp(slider);
    expect(onChange.mock.calls).toEqual([[{ intensity: 150 }]]);
  });

  it("goes back to the automatic choice in one click, only when there is a choice", () => {
    expect(screen.queryByRole("button", { name: "Revenir au choix automatique" })).toBeNull();
    const onChange = show({ manual: true });
    fireEvent.click(screen.getByRole("button", { name: "Revenir au choix automatique" }));
    expect(onChange).toHaveBeenCalledWith({ effects: null, intensity: null });
  });
});
