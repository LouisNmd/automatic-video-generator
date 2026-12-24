import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConfirmProvider } from "../../shared/Confirm";
import { ShotsPanel } from "./ShotsPanel";

afterEach(() => vi.unstubAllGlobals());

const card = {
  index: 0,
  text: "Une phrase.",
  idea: "idée",
  strong: false,
  reason: "Rien ne se passe.",
  before_fr: "Trois personnes regardent.",
  after_fr: "La caisse éclate.",
  refused: "",
  status: "pending",
  ready: true,
  outdated: false,
  revertible: false,
};
const view = { usd_low: 0.05, usd_high: 0.15, total: 4, scenes: [card], excluded: {}, redraw_count: 0, redraw_usd: 0 };

it("shows before and after, and accepts a scene only on a click", async () => {
  const fetched = vi.fn(async (url: string, init?: RequestInit) => {
    const accepted = String(url).endsWith("/accept") && init?.method === "POST";
    const body = accepted
      ? { ...view, redraw_count: 1, redraw_usd: 0.07, scenes: [{ ...card, status: "accepted", ready: false }] }
      : view;
    return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetched);
  const saved = vi.fn();
  render(
    <ConfirmProvider>
      <ShotsPanel run="r" refresh={0} onJob={() => undefined} onSaved={saved} />
    </ConfirmProvider>,
  );
  expect(await screen.findByText("1 image à renforcer sur 4")).toBeTruthy();
  expect(screen.getByText("Après : La caisse éclate.")).toBeTruthy();
  expect(saved).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Accepter" }));
  expect(await screen.findByText("Nouvelle image acceptée.")).toBeTruthy();
  expect(screen.getByText(/1 dessin à refaire/)).toBeTruthy();
  expect(saved).toHaveBeenCalled();
});
