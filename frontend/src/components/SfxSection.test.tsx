import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "./Confirm";
import { SfxSection } from "./SfxSection";

const library = (extra: object = {}) => ({
  folder: "/Users/moi/Video Generator/assets/sfx",
  sounds: [],
  tier: "starter",
  warning: "",
  prompts: { whoosh: "A short whoosh", impact: "A deep hit", riser: "A riser" },
  default_seconds: { whoosh: 0.8, impact: 1, riser: 3 },
  min_seconds: 0.5,
  max_seconds: 10,
  model: "eleven_text_to_sound_v3",
  ...extra,
});
const plan = { action: "génération d'un bruitage", items: [{ step: "sfx", label: "Bruitage « whoosh » de 0.8 s", count: 0, usd_low: 0.0016, usd_high: 0.0016 }], usd_low: 0.0016, usd_high: 0.0016, notes: [], warnings: [], paid: true };

let calls: { url: string; body: Record<string, unknown> | null }[];
let current: ReturnType<typeof library>;

beforeEach(() => {
  calls = [];
  current = library();
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    calls.push({ url: path, body });
    if (path.endsWith("/api/sfx/generate"))
      return body?.confirmed
        ? new Response(JSON.stringify({ id: "j1", status: "running" }), { status: 200 })
        : new Response(JSON.stringify({ detail: "Action payante : confirmez le coût estimé.", plan }), { status: 409 });
    if (path.endsWith("/api/jobs/j1")) return new Response(JSON.stringify({ id: "j1", status: "done", result: { sample: "sfx_whoosh_aaaaaaaa.mp3" } }), { status: 200 });
    if (path.endsWith("/api/sfx/keep")) {
      current = library({ sounds: [{ kind: "whoosh", name: "whoosh_a_b.wav", seconds: 0.5, prompt: "A short whoosh", tier: "starter", too_long: false, listen_url: "/api/sfx/kept/whoosh/whoosh_a_b.wav" }] });
      return new Response(JSON.stringify(current), { status: 200 });
    }
    if (path.endsWith("/api/sfx/remove")) {
      current = library();
      return new Response(JSON.stringify(current), { status: 200 });
    }
    return new Response(JSON.stringify(current), { status: 200 });
  }) as unknown as typeof fetch;
});
afterEach(() => cleanup());

const view = () =>
  render(
    <ConfirmProvider>
      <SfxSection />
    </ConfirmProvider>,
  );

test("generating asks for the cost first, then plays the trial, and keeping lists the sound (#152)", async () => {
  view();
  expect(await screen.findByText(/remplace les sons de l'app pour ce type/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Générer" }));
  await screen.findByText(/Bruitage « whoosh » de 0.8 s/);
  expect(calls.filter((c) => c.url.endsWith("/generate")).map((c) => c.body?.confirmed)).toEqual([false]);
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  expect(await screen.findByLabelText("Essai")).toBeTruthy();
  const request = calls.filter((c) => c.url.endsWith("/generate")).at(-1)?.body;
  expect(request).toEqual({ kind: "whoosh", prompt: "A short whoosh", duration: 0.8, confirmed: true });
  expect(screen.getByRole("button", { name: "Une autre variante" })).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /^Garder/ }));
  expect(await screen.findByLabelText("Écouter whoosh_a_b.wav")).toBeTruthy();
  expect(calls.find((c) => c.url.endsWith("/keep"))?.body).toEqual({ sample: "sfx_whoosh_aaaaaaaa.mp3", kind: "whoosh" });
  await userEvent.click(screen.getByRole("button", { name: "Retirer" }));
  await waitFor(() => expect(screen.queryByLabelText("Écouter whoosh_a_b.wav")).toBeNull());
});

test("a free account shows the licence warning, and a long duration warns about the hit", async () => {
  current = library({ tier: "free", warning: "Compte ElevenLabs gratuit : ces sons ne sont pas utilisables commercialement." });
  view();
  expect(await screen.findByText(/Compte ElevenLabs gratuit/)).toBeTruthy();
  const duration = screen.getByLabelText("Durée (s)") as HTMLInputElement;
  await userEvent.clear(duration);
  await userEvent.type(duration, "6");
  expect(screen.getByText(/Au-delà de 4 s/)).toBeTruthy();
});

test("choosing another type fills its prompt and its default duration", async () => {
  view();
  await screen.findByText(/Bruitages/);
  await userEvent.selectOptions(screen.getByLabelText("Type"), "riser");
  expect((screen.getByLabelText(/Description du son/) as HTMLTextAreaElement).value).toBe("A riser");
  expect((screen.getByLabelText("Durée (s)") as HTMLInputElement).value).toBe("3");
});
