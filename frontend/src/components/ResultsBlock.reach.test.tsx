import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ResultsBlock } from "./ResultsBlock";

const base = {
  run: "r",
  title: "",
  measured: ["youtube"],
  duration: 40,
  scenes: [0, 1, 2, 3, 4].map((i) => ({ index: i, beat: ["hook", "context", "stakes", "turn", "payoff"][i], start: i * 8, duration: 8 })),
  reach: { youtube: { scene: 2, beat: "stakes", seconds: 19, percent: 47.5, through: false } },
  platforms: {
    youtube: { label: "YouTube Shorts", status: "ok", metrics: { views: 10 }, shown: ["views"], fetched_at: "2026-12-03T10:00:00", message: "", candidates: [] },
  },
};

afterEach(() => vi.restoreAllMocks());

function mockFetch(body: unknown) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify(body), { status: 200 }));
}

test("shows the scene reached, the frieze marker and the help text", async () => {
  mockFetch(base);
  render(<ResultsBlock run="r" />);
  await waitFor(() => expect(screen.getByText(/s’arrête pendant la scène 3 \(enjeu\)/)).toBeTruthy());
  expect(screen.getByText(/47.5 % de la vidéo/)).toBeTruthy();
  expect(screen.getByText(/Une moyenne ne dit pas où les gens partent/)).toBeTruthy();
  expect(document.querySelector("[aria-current='true']")?.textContent).toContain("3");
});

test("shows the Instagram skip rate next to the hook, and nothing without timings", async () => {
  mockFetch({
    ...base,
    measured: ["youtube", "instagram"],
    platforms: { ...base.platforms, instagram: { ...base.platforms.youtube, label: "Instagram Reels", metrics: { reels_skip_rate: 0.42 } } },
  });
  const { unmount } = render(<ResultsBlock run="r" />);
  await waitFor(() => expect(screen.getByText(/42 % des vues sont passées/)).toBeTruthy());
  unmount();
  mockFetch({ ...base, scenes: [], reach: {} });
  render(<ResultsBlock run="r" />);
  await waitFor(() => expect(screen.getByText("Résultats")).toBeTruthy());
  expect(screen.queryByText(/Une moyenne ne dit pas/)).toBeNull();
});
