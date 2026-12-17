import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "./Confirm";
import { LayersReview } from "./LayersReview";

const item = {
  id: "decor:desk",
  kind: "decor",
  scenes: [3, 4],
  reasons: ["dessin coupé par le bord (droite)"],
  file: "visuals/layers/decor_desk.png",
  version: "1",
  shared: true,
};

let calls: { url: string; method: string }[];

beforeEach(() => {
  calls = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? "GET" });
    return new Response(JSON.stringify({ layer: {}, warnings: [] }), { status: 200 });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const show = (items: unknown[] = [item]) => {
  const reload = vi.fn();
  render(
    <ConfirmProvider>
      <LayersReview
        run="r"
        items={items as never}
        busy={false}
        reload={reload}
        onError={() => undefined}
        onJob={() => undefined}
      />
    </ConfirmProvider>,
  );
  return reload;
};

test("lists the drawings to check with their scenes and reason, without any action", () => {
  show();
  expect(screen.getByRole("status", { name: "Dessins à vérifier" })).toBeTruthy();
  expect(screen.getByText("Dessins à vérifier (1)")).toBeTruthy();
  expect(screen.getByText(/scènes 3, 4/)).toBeTruthy();
  expect(screen.getByText(/coupé par le bord/)).toBeTruthy();
});

test("shows nothing when there is no drawing to check", () => {
  show([]);
  expect(screen.queryByText(/Dessins à vérifier/)).toBeNull();
});

test("keeping a drawing is free: one PUT, no confirmation", async () => {
  const reload = show();
  await userEvent.click(screen.getByRole("button", { name: "Garder ce dessin quand même" }));
  await waitFor(() => expect(reload).toHaveBeenCalled());
  expect(calls.some((c) => c.method === "PUT" && c.url.endsWith("/layers/keep"))).toBe(true);
});
