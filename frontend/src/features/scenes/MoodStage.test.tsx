import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { MoodStage } from "./MoodStage";
import type { RunCtx } from "../../shared/useRun";

test("« Ambiance » says what will be redrawn before saving, and saves only the mood (#407)", async () => {
  const puts: unknown[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (String(url).endsWith("/script/redraw-plan")) {
      return new Response(JSON.stringify({ items: [{ label: "Personnages : roi" }], usd_high: 0.07 }), { status: 200 });
    }
    puts.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify({ check: { valid: true }, plan: {}, clip_plan: {} }), { status: 200 });
  }) as typeof fetch;
  const onSaved = vi.fn();
  const r = {
    current: "mood",
    busy: false,
    working: () => false,
    detail: { id: "r", setting: "Paris", palette: "warm" },
    guardEdit: () => async () => true,
    onSaved,
  } as unknown as RunCtx;
  render(<MoodStage r={r} />);
  expect(screen.queryByRole("button", { name: "Enregistrer" })).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Palette"), "cold");
  expect(await screen.findByText(/à redessiner : Personnages : roi/)).toBeTruthy();
  expect(puts).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(onSaved).toHaveBeenCalled());
  expect(puts).toEqual([{ palette: "cold", scenes: [], cast: [] }]); // the text did not change: no translation
});
