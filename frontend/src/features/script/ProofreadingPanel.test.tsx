import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail } from "../../api/client";
import { ProofreadingPanel } from "./ProofreadingPanel";

afterEach(cleanup);

test("nothing is ticked, and only the ticked correction is saved", async () => {
  const sent: { method?: string; body: unknown }[] = [];
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    sent.push({ method: init?.method, body: JSON.parse(String(init?.body)) });
    return new Response(JSON.stringify({ valid: true, check: { valid: true } }));
  }) as typeof fetch;
  const fix = { kind: "grammaire", reason: "accord", silent: true };
  const detail = {
    id: "r",
    scenes: [{ index: 0, text: "il son parti" }],
    proofreading: { outdated: false, fixes: [{ ...fix, scene: 0, before: "son parti", after: "sont partis" }] },
  } as unknown as RunDetail;
  render(<ProofreadingPanel detail={detail} busy={false} onRead={() => {}} beforeSave={async () => true} onSaved={() => {}} />);
  const apply = screen.getByRole("button", { name: "Appliquer" });
  expect((apply as HTMLButtonElement).disabled).toBe(true);
  await userEvent.click(screen.getByRole("checkbox"));
  await userEvent.click(apply);
  await waitFor(() => expect(sent.some((s) => s.method === "PUT")).toBe(true));
  expect(sent.find((s) => s.method === "PUT")?.body).toEqual({ scenes: [{ index: 0, text: "il sont partis" }], cast: [] });
});
