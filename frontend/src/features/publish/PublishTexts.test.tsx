import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { PublishTexts } from "./PublishTexts";

test("the publication texts are saved alone: no scene, no mood (#407)", async () => {
  const bodies: Record<string, unknown>[] = [];
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify({ check: { valid: true }, plan: {}, clip_plan: {} }), { status: 200 });
  }) as typeof fetch;
  const saved = vi.fn();
  render(<PublishTexts run="r" title="Le roi" description="d" hashtags={["a"]} published onSaved={saved} />);
  await userEvent.click(screen.getByText("Modifier les textes"));
  expect(screen.getByText("La publication déjà en ligne ne change pas.")).toBeTruthy();
  await userEvent.type(screen.getByLabelText(/Hashtags/), " b");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(bodies).toEqual([{ title: "Le roi", description: "d", hashtags: ["a", "b"], scenes: [], cast: [] }]);
});
