import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ModelsOffer } from "./ParallaxModels";

const view = (ready: boolean, phase = "idle") => ({
  ready,
  missing: ready ? 0 : 242_834_182,
  progress: { phase, received: 0, total: 242_834_182, error: null },
});

let calls: string[] = [];

function server(after: object) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const call = `${init?.method ?? "GET"} ${input}`;
      calls.push(call);
      const body = call.startsWith("POST /api/models/download") ? after : view(false);
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
}

beforeEach(() => window.sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Outils d'image (#422)", () => {
  it("opens once, downloads nothing without a click, and stays away after « Plus tard »", async () => {
    server(view(true));
    const first = render(<ModelsOffer offer text="Sans contour." onReady={() => {}} />);
    await screen.findByText(/243 Mo/);
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Plus tard" }));
    first.unmount();
    render(<ModelsOffer offer text="Sans contour." onReady={() => {}} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Télécharger les outils d'image" })).toBeTruthy();
  });

  it("downloads on the click and tells the board", async () => {
    server(view(true));
    const ready = vi.fn();
    render(<ModelsOffer offer text="Sans contour." onReady={ready} />);
    await userEvent.click(await screen.findByRole("button", { name: "Télécharger" }));
    await waitFor(() => expect(ready).toHaveBeenCalled());
    expect(calls).toContain("POST /api/models/download");
  });
});
