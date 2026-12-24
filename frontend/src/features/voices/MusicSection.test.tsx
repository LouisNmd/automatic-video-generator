import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "../../shared/Confirm";
import { MusicSection } from "./MusicSection";

const kept = { id: "user:Mystere.mp3", name: "Mystere.mp3", title: "Mystere", seconds: 60, prompt: "p", listen_url: "/api/music/user%3AMystere.mp3/audio" };
const library = (extra: object = {}) => ({
  folder: "/Users/moi/Musiques",
  create_folder: "",
  musics: [],
  tier: "starter",
  unavailable: "",
  licence: "Instrumental. Usage commercial permis sur les offres payantes ElevenLabs (hors cinéma, télé, radio et jeux de studio). Vérifiez les conditions de votre offre.",
  prompts_sent: {},
  prompts: { Mystère: "Mysterious background", Épique: "Epic background" },
  default_seconds: 60,
  min_seconds: 15,
  max_seconds: 90,
  model: "music_v2_5",
  models: ["music_v2_5", "music_v2", "music_v1"],
  ...extra,
});
const plan = { action: "génération d'une musique", items: [{ step: "music", label: "Musique instrumentale de 60 s avec Eleven Music", count: 0, usd_low: 0.15, usd_high: 0.15 }], usd_low: 0.15, usd_high: 0.15, notes: [], warnings: [], paid: true };

let calls: { url: string; body: Record<string, unknown> | null }[];
let current: ReturnType<typeof library>;

beforeEach(() => {
  calls = [];
  current = library();
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    calls.push({ url: path, body });
    if (path.endsWith("/generated/generate"))
      return body?.confirmed
        ? new Response(JSON.stringify({ id: "j1", status: "running" }), { status: 200 })
        : new Response(JSON.stringify({ detail: "Action payante : confirmez le coût estimé.", plan }), { status: 409 });
    if (path.endsWith("/api/jobs/j1")) return new Response(JSON.stringify({ id: "j1", status: "done", result: { sample: "musique_aaaaaaaa.mp3" } }), { status: 200 });
    if (path.endsWith("/generated/keep")) {
      current = library({ musics: [kept] });
      return new Response(JSON.stringify(current), { status: 200 });
    }
    if (path.endsWith("/generated/remove")) {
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
      <MusicSection />
    </ConfirmProvider>,
  );

test("generating asks for the cost, plays the trial, keeping lists the music and removing hides it (#153)", async () => {
  view();
  expect(await screen.findByText(/Instrumental\. Usage commercial permis/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Générer" }));
  await screen.findByText(/Musique instrumentale de 60 s/);
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  expect(await screen.findByLabelText("Essai de musique")).toBeTruthy();
  const generate = calls.filter((c) => c.url.endsWith("/generated/generate"));
  expect(generate.map((c) => c.body?.confirmed)).toEqual([false, true]);
  expect(generate.at(-1)?.body).toEqual({ prompt: "Mysterious background", seconds: 60, confirmed: true });
  expect((screen.getByLabelText("Titre") as HTMLInputElement).value).toMatch(/^Mystère \d{4}-\d{2}-\d{2}$/);
  expect(screen.getByRole("button", { name: "Une autre version" })).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Garder cette musique" }));
  expect(await screen.findByLabelText("Écouter Mystere")).toBeTruthy();
  expect(calls.find((c) => c.url.endsWith("/generated/keep"))?.body).toMatchObject({ sample: "musique_aaaaaaaa.mp3" });
  await userEvent.click(screen.getByRole("button", { name: "Retirer" }));
  await waitFor(() => expect(screen.queryByLabelText("Écouter Mystere")).toBeNull());
});

test("choosing a mood fills its prompt; no folder yet says what the app will create", async () => {
  current = library({ create_folder: "/Users/moi/Video Generator/assets/musiques", folder: "" });
  view();
  expect(await screen.findByText(/l'app crée \/Users\/moi\/Video Generator\/assets\/musiques/)).toBeTruthy();
  await userEvent.selectOptions(screen.getByLabelText("Ambiance"), "Épique");
  expect((screen.getByLabelText(/Description de la musique/) as HTMLTextAreaElement).value).toBe("Epic background");
});

test("a free account cannot generate, and the page says why", async () => {
  current = library({ tier: "free", unavailable: "ElevenLabs réserve la génération de musique par API aux offres payantes : passez à une offre Starter." });
  view();
  expect(await screen.findByText(/réserve la génération de musique par API/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Générer" }) as HTMLButtonElement).disabled).toBe(true);
});
