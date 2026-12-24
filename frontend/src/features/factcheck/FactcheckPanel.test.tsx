import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail } from "../../api/client";
import { FactcheckPanel } from "./FactcheckPanel";

const detail = {
  id: "run1",
  max_scene_words: 18,
  max_hook_words: 12,
  scenes: [
    { index: 0, text: "Le roi mangeait des sandwichs.", claims: ["Le roi mangeait des sandwichs"] },
    { index: 1, text: "Il régnait depuis 1700.", claims: ["Il régnait depuis 1700"] },
  ],
  factcheck: {
    checks: [
      {
        scene: 0,
        claim: "Le roi mangeait des sandwichs",
        verdict: "false",
        verdict_label: "FAUX",
        explanation: "Anachronisme.",
        correction: "Le roi mangeait du pain",
        sources: [],
      },
      { scene: 1, claim: "Il régnait depuis 1700", verdict: "confirmed", verdict_label: "confirmé", explanation: "", correction: "", sources: [] },
    ],
    editable_scenes: [0],
    changed_scenes: [1],
    recheck_usd: 0.04,
  },
} as unknown as RunDetail;

const setup = (extra: Partial<Parameters<typeof FactcheckPanel>[0]> = {}) => {
  const props = { run: "run1", detail, busy: false, beforeSave: async () => true, saved: vi.fn(), recheck: vi.fn(), ...extra };
  render(<FactcheckPanel {...props} />);
  return props;
};

test("only a contested scene can be corrected", () => {
  setup();
  expect(screen.getAllByRole("button", { name: "Corriger cette scène" })).toHaveLength(1);
  expect(screen.getByText(/Le roi mangeait des sandwichs\./)).toBeTruthy();
});

test("a changed scene gets a badge and the button counts the scenes to check again", async () => {
  const props = setup();
  expect(screen.getByText("modifiée, à revérifier")).toBeTruthy();
  const button = screen.getByRole("button", { name: /Revérifier les scènes modifiées \(1\)/ });
  expect(button.textContent).toContain("0,04 $");
  await userEvent.click(button);
  expect(props.recheck).toHaveBeenCalled();
});

test("the proposed correction goes into the claim, never into the spoken text", async () => {
  setup();
  await userEvent.click(screen.getByRole("button", { name: "Corriger cette scène" }));
  await userEvent.click(screen.getByRole("button", { name: /Reprendre la correction/ }));
  const text = screen.getByLabelText("Texte de la scène 1") as HTMLTextAreaElement;
  expect(text.value).toBe("Le roi mangeait des sandwichs.");
  expect((screen.getByLabelText("Affirmation 2 de la scène 1") as HTMLInputElement).value).toBe("Le roi mangeait du pain");
});

test("saving sends the text and the claims to the fix route", async () => {
  const bodies: { url: string; body: unknown }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    bodies.push({ url: String(url), body: JSON.parse(String(init?.body)) });
    return new Response(JSON.stringify({ check: { valid: true }, stages: [], plan: {}, warnings: [] }), { status: 200 });
  }) as typeof fetch;
  const props = setup();
  await userEvent.click(screen.getByRole("button", { name: "Corriger cette scène" }));
  const text = screen.getByLabelText("Texte de la scène 1");
  await userEvent.clear(text);
  await userEvent.type(text, "Le roi mangeait du pain.");
  await userEvent.click(screen.getByRole("button", { name: "Retirer l'affirmation 1" }));
  await userEvent.click(screen.getByRole("button", { name: "Ajouter une affirmation" }));
  await userEvent.type(screen.getByLabelText("Affirmation 1 de la scène 1"), "Le roi mangeait du pain");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(props.saved).toHaveBeenCalled());
  expect(bodies[0].url).toContain("/api/runs/run1/scenes/0/factcheck-fix");
  expect(bodies[0].body).toEqual({ text: "Le roi mangeait du pain.", claims: ["Le roi mangeait du pain"] });
});

test("a refused warning cancels the save", async () => {
  globalThis.fetch = vi.fn() as typeof fetch;
  setup({ beforeSave: async () => false });
  await userEvent.click(screen.getByRole("button", { name: "Corriger cette scène" }));
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  expect(globalThis.fetch).not.toHaveBeenCalled();
});

test("nothing can be edited while a task runs", () => {
  setup({ busy: true });
  expect((screen.getByRole("button", { name: "Corriger cette scène" }) as HTMLButtonElement).disabled).toBe(true);
});
