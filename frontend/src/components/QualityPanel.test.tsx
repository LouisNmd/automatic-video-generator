import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { QualityPanel } from "./QualityPanel";

const URL = "https://example.org/docs/attention-sources.md";
const warnings = [
  { stage: "script", rule: "R3", message: "la chute s'étire sur 3 scènes", url: URL },
  { stage: "script", rule: "R11", message: "titre trompeur", scene: 0, url: URL },
  { stage: "voice", rule: "R7", message: "scène 3 : trop vite", url: URL },
];

test("an empty panel says there is no warning", () => {
  render(<QualityPanel warnings={[]} stage="script" />);
  expect(screen.getByText("Aucun avertissement à cette étape.")).toBeTruthy();
});

test("a stage without warning shows an empty panel even when others have some", () => {
  render(<QualityPanel warnings={warnings} stage="cast" />);
  expect(screen.getByText("Aucun avertissement à cette étape.")).toBeTruthy();
});

test("lists every warning of the stage only, with the scene number when there is one", () => {
  render(<QualityPanel warnings={warnings} stage="script" />);
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText(/la chute s'étire/)).toBeTruthy();
  expect(screen.getByText("Scène 1 ·")).toBeTruthy();
  expect(screen.queryByText(/trop vite/)).toBeNull();
});

test("each warning links to the registry in the browser", () => {
  render(<QualityPanel warnings={warnings} stage="voice" />);
  const link = screen.getByRole("link", { name: "Source de la règle R7" });
  expect(link.getAttribute("href")).toBe(URL);
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noreferrer");
});

test("the panel is information only: it renders no button", () => {
  render(<QualityPanel warnings={warnings} stage="script" />);
  expect(screen.queryAllByRole("button")).toHaveLength(0);
});
