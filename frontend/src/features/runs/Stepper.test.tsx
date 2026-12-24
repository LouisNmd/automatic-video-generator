import { cleanup, render, screen } from "@testing-library/react";
import type { StageState } from "../../api/client";
import { Stepper } from "./Stepper";

afterEach(cleanup);

const stage = (name: string, label: string, status: string, extra: Partial<StageState> = {}): StageState =>
  ({ stage: name, label, status, stale_reason: null, error: null, detail: null, ...extra }) as unknown as StageState;

test("the eight states have eight different accessible labels, and a locked stage says what to validate first", () => {
  const stages = [
    stage("script", "Script", "validated"),
    stage("factcheck", "Vérification", "to_validate"),
    stage("hook", "Accroche", "skipped"),
    stage("voice", "Voix", "running", { detail: "40 %" }),
    stage("cast", "Personnages", "stale", { stale_reason: "le look a changé" }),
    stage("keyframes", "Images clés", "failed", { error: "refusé" }),
    stage("assemble", "Assemblage", "ready"),
    stage("publish", "Publication", "locked"),
  ];
  render(<Stepper stages={stages} current="factcheck" onSelect={() => undefined} />);
  const states = screen
    .getAllByRole("button")
    .map((b) => (b.getAttribute("aria-label") ?? "").split(" : ")[1]);
  expect(new Set(states).size).toBe(8);
  expect(states).toEqual(["validée", "à valider", "sans objet", "en cours", "à revalider", "en échec", "prête", "verrouillée"]);
  const locked = screen.getByRole("button", { name: /Publication : verrouillée/ });
  expect(locked.getAttribute("title")).toBe("Validez d'abord « Vérification »");
  expect(screen.getByRole("button", { name: /Vérification/ }).getAttribute("aria-current")).toBe("step");
  // The state is only written when it asks for an action or gives a progress.
  expect(screen.getByText("à revalider")).toBeTruthy();
  expect(screen.queryByText("validée")).toBeNull();
});

test("a forced stage says so", () => {
  render(<Stepper stages={[stage("voice", "Voix", "validated", { forced: true })]} current={null} onSelect={() => undefined} />);
  expect(screen.getByText("validée de force")).toBeTruthy();
  expect(screen.getByRole("button", { name: "1. Voix : validée de force" })).toBeTruthy();
});
