import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { VariantComparison } from "./VariantComparison";

const compared = [
  { platform: "youtube", name: "averageViewDuration", label: "Durée moyenne (s)" },
  { platform: "youtube", name: "shares", label: "Partages" },
];
const base = { runs: [], compared, min_videos: 5, unrecorded: 0 };

test("shows nothing without any group", () => {
  const { container } = render(<VariantComparison list={{ ...base, comparisons: [] }} />);
  expect(container.firstChild).toBeNull();
});

test("a small group shows its video count and no average, and the warning is always there", () => {
  render(
    <VariantComparison
      list={{
        ...base,
        comparisons: [
          { key: "title", label: "Titre à l'écran", groups: [{ value: "yes", label: "avec titre", videos: 2, measured: { youtube: 2 }, means: {} }] },
        ],
      }}
    />,
  );
  expect(screen.getByRole("note").textContent).toContain("n'est pas une preuve");
  expect(screen.getByText("(2 vidéos)")).toBeTruthy();
  expect(screen.getByText(/Trop peu de vidéos relevées pour comparer \(2 sur 5/)).toBeTruthy();
});

test("a group big enough shows its averages, and videos without a log are mentioned", () => {
  render(
    <VariantComparison
      list={{
        ...base,
        unrecorded: 3,
        comparisons: [
          {
            key: "music",
            label: "Musique",
            groups: [
              { value: "yes", label: "avec musique", videos: 6, measured: { youtube: 6 }, means: { youtube: { averageViewDuration: 14.5, shares: 3 } } },
              { value: "no", label: "sans musique", videos: 1, measured: {}, means: {} },
            ],
          },
        ],
      }}
    />,
  );
  expect(screen.getByText(/Durée moyenne \(s\) 14.5 · Partages 3/)).toBeTruthy();
  expect(screen.getByText(/3 vidéo\(s\) publiée\(s\) n'ont pas de variantes/)).toBeTruthy();
  expect(screen.getByText("(1 vidéo)")).toBeTruthy();
});
