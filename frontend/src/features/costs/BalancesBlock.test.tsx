import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ConfirmProvider, useConfirm, withConfirmation } from "../../shared/Confirm";
import { BalancesBlock } from "./BalancesBlock";
import { api, json, type Plan } from "../../api/client";

const card = (over: Record<string, unknown>) => ({
  service: "x", label: "X", source: "real", status: "ok", message: "", unit: "usd", warnings: [], console_url: "https://console.example", can_enter: false, ...over,
});
let calls: { url: string; method: string; body: unknown }[];
let view: Record<string, unknown>;

beforeEach(() => {
  calls = [];
  view = {
    usd_to_eur: 0.9,
    admin_key_set: false,
    balances: [
      card({ service: "elevenlabs", label: "ElevenLabs", unit: "characters", value: 26000, used: 4000, limit: 30000, reset_at: "2026-12-20T00:00:00+00:00", videos_left: 12 }),
      card({ service: "wavespeed", label: "WaveSpeedAI", status: "denied", message: "WaveSpeedAI refuse cette clé" }),
      card({ service: "claude", label: "Claude", source: "estimated", value: 9.25, eur: 8.33, entered_at: "2026-12-08T10:00:00+01:00", can_enter: true, warnings: ["Estimation : les appels faits hors de l'app ne sont pas comptés."] }),
      card({ service: "gemini", label: "Gemini", source: "estimated", status: "not_entered", message: "Saisissez le solde affiché sur la console pour suivre ce qu'il reste.", can_enter: true }),
    ],
  };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify(view), { status: 200 });
  }) as typeof fetch;
});
afterEach(() => cleanup());

test("real and estimated balances, one card per service, an error stays on its own card", async () => {
  render(<BalancesBlock />);
  expect(await screen.findByText(/26.000 caractères/)).toBeTruthy();
  expect(screen.getByText("≈ 12 vidéos restantes")).toBeTruthy();
  expect(screen.getByText(/remise à zéro le/)).toBeTruthy();
  expect(screen.getByText("WaveSpeedAI refuse cette clé")).toBeTruthy();
  expect(screen.getAllByText("estimé")).toHaveLength(2);
  expect(screen.getByText(/Dernière saisie/)).toBeTruthy();
  expect(screen.getByText(/hors de l'app ne sont pas comptés/)).toBeTruthy();
  expect(screen.getByText(/Saisissez le solde affiché/)).toBeTruthy();
});

test("typing a balance sends it, and « Actualiser » forces a new reading", async () => {
  render(<BalancesBlock />);
  const claude = await screen.findByRole("article", { name: "Claude" });
  const input = claude.querySelector("input") as HTMLInputElement;
  await userEvent.type(input, "12,5");
  await userEvent.click(claude.querySelector("button[type=submit]") as HTMLButtonElement);
  await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.url === "/api/balances/claude")).toBe(true));
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ usd: 12.5 });
  await userEvent.click(screen.getByRole("button", { name: "Actualiser" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/balances?refresh=true")).toBe(true));
});

test("a negative or empty amount cannot be sent; real balances have no entry form", async () => {
  render(<BalancesBlock />);
  const claude = await screen.findByRole("article", { name: "Claude" });
  await userEvent.type(claude.querySelector("input") as HTMLInputElement, "-3");
  expect((claude.querySelector("button[type=submit]") as HTMLButtonElement).disabled).toBe(true);
  const eleven = screen.getByRole("article", { name: "ElevenLabs" });
  expect(eleven.querySelector("input")).toBeNull();
});

test("the confirmation shows the low-balance warnings and still lets the user confirm", async () => {
  const warning = "Solde WaveSpeedAI : 1,20 $ ; ces clips coûtent environ 2,40 $. Rechargez avant de confirmer.";
  const plan: Plan = { action: "animate", items: [], usd_low: 2.4, usd_high: 2.4, notes: [], warnings: [warning], paid: true };
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) =>
    JSON.parse(String(init?.body)).confirmed
      ? new Response(JSON.stringify({ id: "job" }), { status: 200 })
      : new Response(JSON.stringify({ detail: "Action payante", plan }), { status: 409 }),
  ) as typeof fetch;
  const done = vi.fn();
  function Animate() {
    const ask = useConfirm();
    return (
      <button onClick={async () => done(await withConfirmation(ask, "Animer", (confirmed) => api("/x", json("POST", { confirmed }))))}>
        go
      </button>
    );
  }
  render(
    <ConfirmProvider>
      <Animate />
    </ConfirmProvider>,
  );
  await userEvent.click(screen.getByText("go"));
  expect((await screen.findByRole("alert")).textContent).toBe(warning);
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  await waitFor(() => expect(done).toHaveBeenCalledWith({ id: "job" }));
});
