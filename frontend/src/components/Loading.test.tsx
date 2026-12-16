import { render, screen } from "@testing-library/react";
import { Elapsed, ImageLoading, PhaseList, Skeleton, WaveLoading, formatElapsed } from "./Loading";

describe("composants de chargement", () => {
  it("writes the elapsed time without ever making a percentage", () => {
    expect(formatElapsed(4)).toBe("4 s");
    expect(formatElapsed(65)).toBe("1 min 05 s");
    expect(formatElapsed(-3)).toBe("0 s");
  });

  it("the elapsed time and the decorations are hidden from screen readers", () => {
    const { container } = render(
      <>
        <Elapsed startedAt={new Date(Date.now() - 12_000).toISOString()} active />
        <Skeleton />
        <ImageLoading />
        <WaveLoading />
      </>,
    );
    for (const el of Array.from(container.children)) expect(el.getAttribute("aria-hidden")).toBe("true");
  });

  it("nothing is shown without a start date", () => {
    const { container } = render(<Elapsed startedAt={null} active />);
    expect(container.firstChild).toBeNull();
  });

  it("the phase list marks the current one in words, not only by a symbol", () => {
    render(
      <PhaseList
        phases={[
          { id: "writing", label: "Écriture" },
          { id: "review", label: "Relecture" },
        ]}
        current="review"
      />,
    );
    expect(screen.getByText(/Relecture/).textContent).toContain("(en cours)");
    expect(screen.getByText(/Écriture/).textContent).toContain("(fait)");
  });
});
