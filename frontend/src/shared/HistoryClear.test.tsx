import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ConfirmProvider } from "./Confirm";
import { HistoryClear } from "./HistoryClear";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const usage = (versions: number, bytes: number, unlisted = 0) => ({
  versions,
  bytes,
  places: versions ? [{ place: "scene_03", kind: "scene", name: "3", versions, bytes }] : [],
  unlisted_files: unlisted,
  unlisted_bytes: 0,
});

function stub(current: ReturnType<typeof usage>) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url: String(url), method });
      const reply = (status: number, body: unknown) =>
        new Response(JSON.stringify(body), {
          status,
          headers: { "content-type": "application/json" },
        });
      if (method === "GET") return reply(200, current);
      if (!String(url).includes("confirmed=true"))
        return reply(409, {
          detail: "3 anciennes images, 4,5 Mo, seront supprimées définitivement. Les images actuelles ne changent pas.",
          usage: current,
        });
      return reply(200, {
        cleared: { files: 3, bytes: 4500000 },
        usage: usage(0, 0),
      });
    }),
  );
  return calls;
}

const mount = (scope?: { kind: "scene" | "cast"; name: string }, onDone = () => undefined) =>
  render(
    <ConfirmProvider>
      <HistoryClear run="r1" scope={scope} busy={false} refresh={0} onDone={onDone} onError={() => undefined} />
    </ConfirmProvider>,
  );

it("says how many versions and how much room, and deletes nothing before the written confirmation", async () => {
  const calls = stub(usage(3, 4500000, 2));
  const done = vi.fn();
  mount(undefined, done);
  const button = await screen.findByRole("button", {
    name: "Vider l'historique des images (3 versions, 4,5 Mo)",
  });
  expect(screen.getByText(/ne seront pas supprimés/)).toBeTruthy(); // the files without entry are named

  await userEvent.click(button);
  expect(await screen.findByText(/3 anciennes images, 4,5 Mo, seront supprimées définitivement/)).toBeTruthy();
  expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/runs/r1/images/history"]);

  await userEvent.click(screen.getByRole("button", { name: "Supprimer définitivement" }));
  await waitFor(() => expect(done).toHaveBeenCalled());
  expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual([
    "/api/runs/r1/images/history",
    "/api/runs/r1/images/history?confirmed=true",
  ]);
});

it("deletes nothing when the person cancels", async () => {
  const calls = stub(usage(3, 4500000));
  const done = vi.fn();
  mount(undefined, done);
  await userEvent.click(await screen.findByRole("button", { name: /Vider l'historique/ }));
  await userEvent.click(await screen.findByRole("button", { name: "Annuler" }));
  expect(done).not.toHaveBeenCalled();
  expect(calls.some((c) => c.url.includes("confirmed"))).toBe(false);
});

it("is greyed out and explained when there is nothing to delete", async () => {
  stub(usage(0, 0));
  mount();
  const button = await screen.findByRole("button", {
    name: /Vider l'historique/,
  });
  expect((button as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText(/Aucune ancienne image à supprimer/)).toBeTruthy();
});

it("clears one image only, on its own route", async () => {
  const calls = stub(usage(3, 4500000));
  mount({ kind: "scene", name: "3" });
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Supprimer les anciennes versions de cette image",
    }),
  );
  await userEvent.click(await screen.findByRole("button", { name: "Supprimer définitivement" }));
  await waitFor(() =>
    expect(calls.some((c) => c.url === "/api/runs/r1/images/scene/3/history?confirmed=true")).toBe(true),
  );
});
