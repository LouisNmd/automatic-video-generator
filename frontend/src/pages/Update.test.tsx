import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { UpdateView } from "../api/client";
import { UpdateSection } from "../features/update/UpdateSection";
import { ConfirmProvider } from "../shared/Confirm";
import { UpdateBanner } from "../features/update/UpdateBanner";
import { UpdateDialog } from "../features/update/UpdateDialog";

const view = (over: Partial<UpdateView> = {}): UpdateView => ({
  current: "1.1.0",
  latest: "1.2.0",
  available: true,
  url: "https://example.invalid/release",
  size: 90_000_000,
  notes: "<b>Nouveau</b>",
  untested: false,
  can_install: true,
  reason: null,
  error: null,
  progress: { phase: "idle", received: 0, total: 0 },
  last: null,
  previous_version: null,
  previous_size: null,
  failed_version: null,
  ...over,
});

/** Answers each « METHOD path » with the next value of its list (the last one stays). */
function server(routes: Record<string, unknown[]>) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    calls.push(key);
    const queue = routes[key] ?? [];
    const body = queue.length > 1 ? queue.shift() : queue[0];
    const status = body && typeof body === "object" && "detail" in body ? 422 : 200;
    return Promise.resolve(new Response(JSON.stringify(body ?? {}), { status }));
  });
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("one click downloads with its progress, then installs and says the app closes", async () => {
  const calls = server({
    "POST /api/update/download": [view({ progress: { phase: "downloading", received: 0, total: 90_000_000 } })],
    "GET /api/update/progress": [
      { phase: "downloading", received: 45_000_000, total: 90_000_000 },
      { phase: "ready", received: 90_000_000, total: 90_000_000 },
    ],
    "POST /api/update/install": [view()],
  });
  render(<UpdateDialog update={view()} onClose={() => {}} poll={5} />);
  expect(screen.getByText("<b>Nouveau</b>")).toBeTruthy(); // notes are text, never HTML
  fireEvent.click(screen.getByRole("button", { name: "Mettre à jour" }));
  await screen.findByText(/45 Mo sur 90 Mo/);
  await screen.findByText("L'app va se fermer et se rouvrir.");
  expect(calls).toContain("POST /api/update/install");
});

test("cancel stops the download and installs nothing", async () => {
  const calls = server({
    "POST /api/update/download": [view({ progress: { phase: "downloading", received: 1, total: 2 } })],
    "GET /api/update/progress": [{ phase: "downloading", received: 1, total: 2 }],
    "POST /api/update/cancel": [view()],
  });
  render(<UpdateDialog update={view()} onClose={() => {}} poll={50} />);
  fireEvent.click(screen.getByRole("button", { name: "Mettre à jour" }));
  fireEvent.click(await screen.findByRole("button", { name: "Annuler" }));
  await screen.findByRole("button", { name: "Mettre à jour" });
  expect(calls).not.toContain("POST /api/update/install");
});

test("a failure is shown with the manual link", async () => {
  server({
    "POST /api/update/download": [view({ progress: { phase: "downloading", received: 0, total: 2 } })],
    "GET /api/update/progress": [{ phase: "error", received: 0, total: 0, error: "Fichier différent : rien n'a été modifié." }],
  });
  render(<UpdateDialog update={view()} onClose={() => {}} poll={5} />);
  fireEvent.click(screen.getByRole("button", { name: "Mettre à jour" }));
  expect((await screen.findByRole("alert")).textContent).toContain("rien n'a été modifié");
  expect(screen.getByRole("link", { name: "Télécharger à la main" })).toBeTruthy();
});

test("after the restart the banner says what happened and does not push the failed version again", async () => {
  server({
    "GET /api/update": [
      view({ current: "1.1.0", failed_version: "1.2.0", last: { outcome: "rolled_back", version: "1.2.0", previous: "1.1.0" } }),
    ],
    "POST /api/update/dismiss": [view({ failed_version: "1.2.0" })],
  });
  render(<UpdateBanner />);
  await screen.findByText(/La version 1.2.0 n'a pas démarré, vous êtes revenu à 1.1.0/);
  expect(screen.queryByRole("button", { name: "Voir et mettre à jour" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
  await waitFor(() => expect(screen.queryByText(/vous êtes revenu/)).toBeNull());
  expect(screen.getByRole("button", { name: "Réessayer" })).toBeTruthy();
});

test("settings: check on demand, and going back asks first", async () => {
  const calls = server({
    "GET /api/update": [view({ available: false, previous_version: "1.0.0", previous_size: 210_000_000 })],
    "POST /api/update/check": [view({ available: false })],
    "POST /api/update/rollback": [view()],
  });
  render(
    <ConfirmProvider>
      <UpdateSection />
    </ConfirmProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Revenir à la version précédente (1.0.0, 210 Mo)" }));
  expect(calls).not.toContain("POST /api/update/rollback");
  fireEvent.click(screen.getByRole("button", { name: "Revenir" }));
  await screen.findByText("L'app va se fermer et se rouvrir.");
  fireEvent.click(screen.getByRole("button", { name: "Rechercher une mise à jour" }));
  await screen.findByText("Vous avez la dernière version.");
});
