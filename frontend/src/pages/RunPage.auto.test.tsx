import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail, StageState } from "../api/client";
import { ConfirmProvider } from "../shared/Confirm";
import { RunPage } from "./RunPage";

/* « Tout faire d'une traite » on the video page (#528). */

const stage = (name: string, label: string, status: string, auto = false) =>
  ({ stage: name, label, status, auto, stale_reason: null, error: null, detail: null }) as unknown as StageState;

const base = {
  id: "r1",
  topic: "Le roi",
  title: "Le roi",
  version: "v1",
  stages: [stage("script", "Script", "validated", true), stage("voice", "Voix", "ready")],
  scenes: [],
  cast: [],
  steps: {},
  published: [],
  quality: [],
  problems: [],
  missing: [],
  finish_label: "Reprendre d'une traite",
  auto: {
    state: "stopped",
    title: "Arrêtée à l'étape « Voix »",
    message: "Clé refusée. Réglez le problème, puis « Reprendre d'une traite ».",
    claims: [],
    stop_stage: "voice",
    cost: "3,45 $ dépensés : 0,25 $ de plus que le maximum prévu",
    over_budget: true,
    review: [{ stage: "script", scene: null, where: "Script", text: "Phrase corrigée." }],
  },
} as unknown as RunDetail;

let detail: RunDetail;
let posted: { path: string; body: Record<string, unknown> }[];

beforeEach(() => {
  detail = base;
  posted = [];
  window.location.hash = "";
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    if (path.startsWith("/api/jobs") || path === "/api/clips/models") return new Response("[]", { status: 200 });
    if (init?.method === "POST") {
      posted.push({ path, body: JSON.parse(String(init.body)) as Record<string, unknown> });
      const plan = { action: "auto", items: [], usd_low: 0.6, usd_high: 1.5, notes: ["Gardez le Mac ouvert et branché."], paid: true };
      return new Response(JSON.stringify({ detail: "Action payante", plan }), { status: 409 });
    }
    return new Response(JSON.stringify(detail), { status: 200 });
  }) as typeof fetch;
});

afterEach(cleanup);

const open = () =>
  render(
    <ConfirmProvider>
      <RunPage id="r1" />
    </ConfirmProvider>,
  );

test("a stopped chain says why, what it cost and what to look at, and one confirmation takes it up again", async () => {
  open();
  expect(await screen.findByText("Arrêtée à l'étape « Voix »")).toBeTruthy();
  expect(screen.getByText(/de plus que le maximum prévu/).className).toBe("error");
  expect(screen.getByText("Phrase corrigée.", { exact: false })).toBeTruthy();
  expect(posted).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Reprendre d'une traite" }));
  expect(await screen.findByText("Gardez le Mac ouvert et branché.")).toBeTruthy();
  expect(posted).toEqual([{ path: "/api/runs/r1/auto", body: { confirmed: false } }]);
});

test("a stage done by the chain is never shown as validated, and « Valider » is offered for it", async () => {
  open();
  const script = await screen.findByRole("button", { name: "1. Script : fait automatiquement, non relu" });
  expect(script.textContent).toContain("non relu");
  await userEvent.click(script);
  expect(await screen.findByText("Fait automatiquement, non relu. Relisez, puis « Valider ».")).toBeTruthy();
  expect(screen.queryByText(/Cette étape est validée/)).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Valider" })).toBeTruthy());
});

test("a finished chain with nothing to report says to watch the video", async () => {
  detail = {
    ...base,
    finish_label: null,
    auto: { state: "done", title: "Vidéo non relue", cost: "1,12 $ dépensés sur 0,60 à 1,50 $ prévus", over_budget: false, claims: [], review: [] },
  } as unknown as RunDetail;
  open();
  expect(await screen.findByText("Rien de particulier à revoir. Regardez la vidéo avant de publier.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /d'une traite/ })).toBeNull();
});
