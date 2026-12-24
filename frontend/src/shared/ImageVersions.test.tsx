import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ImageVersion } from "../api/client";
import { ImageVersions } from "./ImageVersions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const version = (id: string, kind: string, date: string): ImageVersion =>
  ({
    id,
    kind,
    date,
    image: { path: `visuals/_remplacées/scene_03.${id}.png`, version: id },
  }) as ImageVersion;

const old = [version("v2", "generated", "2026-12-16T10:05:00"), version("v1", "manuel", "2026-12-15T09:00:00")];

function stubRestore(redrawn: number[] = []) {
  const calls: { url: string; body: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith("/images/history"))
        return new Response(JSON.stringify({ versions: 0, bytes: 0, places: [] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      calls.push({ url: String(url), body: String(init?.body ?? "") });
      return new Response(JSON.stringify({ plan: { items: [] }, redrawn_scenes: redrawn }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }),
  );
  return calls;
}

const props = {
  run: "r1",
  kind: "scene" as const,
  name: "3",
  current: { path: "visuals/scene_03.png", version: "now" },
  busy: false,
  onError: () => undefined,
};

it("lists the versions with their date and origin, and shows one large without paying anything", async () => {
  const calls = stubRestore();
  render(
    <ImageVersions
      {...props}
      versions={old}
      comparedFrom={null}
      onDone={() => undefined}
      onDismiss={() => undefined}
    />,
  );
  await userEvent.click(screen.getByText("Versions (2)"));
  expect(screen.getByText("générée")).toBeTruthy();
  expect(screen.getByText("déposée par vous")).toBeTruthy();
  await userEvent.click(screen.getAllByRole("button", { name: /^Version du/ })[0]);
  expect(screen.getByAltText(/^Version du/)).toBeTruthy();
  expect(calls).toEqual([]); // looking is free and sends nothing
});

it("goes back with one more click, no payment dialog, and says nothing is paid", async () => {
  const calls = stubRestore();
  const onDone = vi.fn();
  render(<ImageVersions {...props} versions={old} comparedFrom={null} onDone={onDone} onDismiss={() => undefined} />);
  await userEvent.click(screen.getByText("Versions (2)"));
  await userEvent.click(screen.getAllByRole("button", { name: /^Version du/ })[1]);
  await userEvent.click(screen.getByRole("button", { name: "Reprendre cette version" }));
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(calls).toHaveLength(1);
  expect(calls[0].url).toContain("/images/scene/3/restore");
  expect(JSON.parse(calls[0].body)).toEqual({ version: "v1" });
  expect(screen.getByRole("status").textContent).toContain("Rien n'est payé");
});

it("shows the old and the new image side by side after a redraw, and keeps the new one on request", async () => {
  stubRestore();
  const onDismiss = vi.fn();
  // The person asked for a redraw when there was one version; there are two now.
  render(<ImageVersions {...props} versions={old} comparedFrom={1} onDone={() => undefined} onDismiss={onDismiss} />);
  expect(screen.getByAltText("Ancienne image")).toBeTruthy();
  expect(screen.getByAltText("Nouvelle image")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Garder la nouvelle" }));
  expect(onDismiss).toHaveBeenCalled();
});

it("takes the old one back from the comparison and names the shots of a character", async () => {
  const calls = stubRestore([0, 2]);
  render(
    <ImageVersions
      {...props}
      kind="cast"
      name="roi"
      versions={old}
      comparedFrom={1}
      onDone={() => undefined}
      onDismiss={() => undefined}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Reprendre l'ancienne" }));
  await waitFor(() => expect(screen.getByRole("status").textContent).toContain("scènes 1, 3"));
  expect(JSON.parse(calls[0].body)).toEqual({ version: "v2" });
});

it("shows nothing when there is no history", () => {
  stubRestore();
  render(
    <ImageVersions {...props} versions={[]} comparedFrom={null} onDone={() => undefined} onDismiss={() => undefined} />,
  );
  expect(screen.queryByText(/Versions/)).toBeNull();
});
