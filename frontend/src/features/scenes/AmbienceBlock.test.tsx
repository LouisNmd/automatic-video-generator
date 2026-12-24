import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AmbienceView, JobView, SceneAmbience } from "../../api/client";
import { AmbienceBlock } from "./AmbienceBlock";

const sound = (extra: Partial<SceneAmbience> = {}): SceneAmbience => ({
  scene: 0,
  text: "",
  english: "",
  translated: true,
  seconds: 4.2,
  state: "none",
  enabled: true,
  audio: null,
  estimate_usd: 0.0085,
  spent_usd: 0,
  warnings: [],
  ...extra,
});

const view = (scene: SceneAmbience): AmbienceView => ({
  available: true,
  reason: null,
  scenes: [scene],
  missing: [],
  missing_usd: 0,
});

const ready = sound({
  text: "mouettes",
  english: "seagulls, continuous ambience, no music, no voice",
  state: "ready",
  audio: { path: "ambiance/scene_00.mp3", version: "1" },
});

afterEach(() => vi.unstubAllGlobals());

function show(data: AmbienceView) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return Promise.resolve(new Response(JSON.stringify(data), { status: 200 }));
  });
  const task = vi.fn((_title: string, send: (confirmed: boolean) => Promise<JobView>) =>
    send(false).then(() => undefined),
  );
  render(
    <AmbienceBlock run="r" scene={0} view={data} busy={false} task={task} onChanged={vi.fn()} onError={vi.fn()} />,
  );
  return calls;
}

describe("bruitage de la scène (#276)", () => {
  it("dit pourquoi rien n'est possible sans voix", () => {
    show({ available: false, reason: "Générez d'abord la voix.", scenes: [], missing: [], missing_usd: 0 });
    expect(screen.getByText("Générez d'abord la voix.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("envoie le texte tapé à la génération", async () => {
    const calls = show(view(sound()));
    const button = screen.getByRole("button", { name: /Générer le bruitage/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "des mouettes" } });
    fireEvent.click(screen.getByRole("button", { name: /Générer le bruitage/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].url).toBe("/api/runs/r/scenes/0/ambience");
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ text: "des mouettes", confirmed: false });
  });

  it("propose écouter, décocher, retirer et un nouveau tirage", async () => {
    const calls = show(view({ ...ready, warnings: ["Bruitage plus court que la scène."] }));
    expect(screen.getByLabelText("Bruitage de la scène 1", { selector: "audio" })).toBeTruthy();
    expect(screen.getByText(/Envoyé à ElevenLabs : seagulls/)).toBeTruthy();
    expect(screen.getByText("Bruitage plus court que la scène.")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /Utiliser dans la vidéo/ }));
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    fireEvent.click(screen.getByRole("button", { name: /Régénérer/ }));
    await waitFor(() => expect(calls.length).toBe(3));
    expect(calls.map((c) => `${c.init?.method} ${c.url}`)).toEqual([
      "PUT /api/runs/r/scenes/0/ambience",
      "DELETE /api/runs/r/scenes/0/ambience",
      "POST /api/runs/r/scenes/0/ambience/regenerate",
    ]);
  });
});
