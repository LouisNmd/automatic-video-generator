import { render, screen } from "@testing-library/react";
import type { RunSummary } from "../../api/client";
import { RunCard } from "./RunsPage";

const base: RunSummary = {
  id: "20261201_100000_roi",
  topic: "Le roi",
  created_at: "2026-12-01T10:00:00",
  title: "Le roi 👑",
  steps: {
    script: { status: "done", detail: "12 scènes" },
    voice: { status: "failed", error: "quota ElevenLabs dépassé" },
    visuals: { status: "pending" },
  },
  thumbnail: "visuals/scene_00.png",
  has_final: false,
  published: [{ platform: "youtube", url: "https://youtu.be/x", at: "", status: "", method: "" }],
  locked: false,
  error: null,
};

test("a run shows its steps, the step error and its publications", () => {
  const { container } = render(<RunCard run={base} />);
  expect(screen.getByRole("heading", { name: "Le roi 👑" })).toBeTruthy();
  expect(screen.getByLabelText("Voix : en échec — quota ElevenLabs dépassé")).toBeTruthy();
  expect(screen.getByLabelText("Script : fait — 12 scènes")).toBeTruthy();
  expect(screen.getByText("Pas encore montée")).toBeTruthy();
  expect(screen.getByRole("link", { name: "YouTube" }).getAttribute("href")).toBe("https://youtu.be/x");
  expect(container.querySelector("img")?.getAttribute("src")).toBe(
    "/api/runs/20261201_100000_roi/files/visuals/scene_00.png",
  );
});

test("an unreadable or incomplete run is shown without crashing", () => {
  render(<RunCard run={{ ...base, title: null, thumbnail: null, steps: {}, error: "manifest.json illisible" }} />);
  expect(screen.getByText("manifest.json illisible")).toBeTruthy();
  expect(screen.getByText("Pas d'image")).toBeTruthy();
});
