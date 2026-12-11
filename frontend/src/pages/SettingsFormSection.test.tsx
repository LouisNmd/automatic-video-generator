import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import { SettingsFormSection } from "./SettingsFormSection";

const clips = {
  provider: "wavespeed",
  model: "magi-2",
  wavespeed: { requests_per_minute: 5 },
  sandai: { requests_per_minute: 18 },
};

const form = {
  json_schema: {
    type: "object",
    properties: {
      clips: {
        type: "object",
        properties: {
          provider: { type: "string", enum: ["wavespeed", "sandai"] },
          model: { type: "string" },
          wavespeed: { type: "object", properties: { requests_per_minute: { type: "number" } } },
          sandai: { type: "object", properties: { requests_per_minute: { type: "number" } } },
        },
      },
    },
  },
  sections: { clips: ["Clips animés", ""] },
  labels: {
    "clips.provider": ["Fournisseur", ""],
    "clips.model": ["Modèle", ""],
    "clips.wavespeed": ["WaveSpeedAI", ""],
    "clips.sandai": ["Sand AI", ""],
    "clips.wavespeed.requests_per_minute": ["WaveSpeedAI : créations par minute", ""],
    "clips.sandai.requests_per_minute": ["Sand AI : requêtes par minute", ""],
  },
  hidden: [],
  values: { clips },
  defaults: { clips },
  choices: {
    "clips.provider": { wavespeed: "WaveSpeedAI", sandai: "Sand AI" },
    "clips.model": { "magi-2": "MAGI-2 : 0,0800 $/s", "kling-v4.0": "Kling 4.0 : 0,1413 $/s" },
  },
  show_when: {
    "clips.sandai": [
      [
        { field: "clips.provider", equals: "sandai", differs: null },
        { field: "clips.model", equals: "magi-2", differs: null },
      ],
    ],
    "clips.wavespeed": [
      [{ field: "clips.provider", equals: "wavespeed", differs: null }],
      [{ field: "clips.model", equals: null, differs: "magi-2" }],
    ],
  },
  pinned: {
    "clips.provider": { field: "clips.model", allowed: ["magi-2"], value: "wavespeed", note: "WaveSpeedAI (imposé par ce modèle)" },
  },
};

beforeEach(() => {
  globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(form), { status: 200 })) as unknown as typeof fetch;
});

test("only the block of the chosen provider is shown, and a model other than MAGI-2 pins the provider", async () => {
  render(<SettingsFormSection />);
  expect(await screen.findByLabelText("Modèle")).toBeTruthy();
  expect(screen.getByRole("option", { name: "MAGI-2 : 0,0800 $/s" })).toBeTruthy();
  expect(screen.getByLabelText("WaveSpeedAI : créations par minute")).toBeTruthy();
  expect(screen.queryByLabelText("Sand AI : requêtes par minute")).toBeNull();

  await userEvent.selectOptions(screen.getByLabelText("Fournisseur"), "sandai");
  expect(screen.getByLabelText("Sand AI : requêtes par minute")).toBeTruthy();
  expect(screen.queryByLabelText("WaveSpeedAI : créations par minute")).toBeNull();

  await userEvent.selectOptions(screen.getByLabelText("Modèle"), "kling-v4.0");
  const provider = screen.getByLabelText("Fournisseur") as HTMLSelectElement;
  await waitFor(() => expect(provider.disabled).toBe(true));
  expect(provider.value).toBe("wavespeed");
  expect(screen.getByRole("option", { name: "WaveSpeedAI (imposé par ce modèle)" })).toBeTruthy();
  expect(screen.getByLabelText("WaveSpeedAI : créations par minute")).toBeTruthy();
  expect(screen.queryByLabelText("Sand AI : requêtes par minute")).toBeNull();
});

test("a folder setting has « Choisir… » and « Retirer », and shows the state of the folder (#150)", async () => {
  const folderForm = {
    ...form,
    json_schema: {
      type: "object",
      properties: { assembler: { type: "object", properties: { music_folder: { type: "string" } } } },
    },
    sections: { assembler: ["Montage", ""] },
    labels: { "assembler.music_folder": ["Dossier de musiques", "Les musiques apparaissent au Montage."] },
    values: { assembler: { music_folder: "/Users/moi/Musique" } },
    defaults: { assembler: { music_folder: "" } },
    choices: {},
    show_when: {},
    pinned: {},
  };
  const calls: { url: string; body: unknown }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    calls.push({ url: path, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (path.endsWith("/api/settings/folders"))
      return new Response(
        JSON.stringify({
          sfx: { defined: false, exists: false, count: 0, message: "" },
          music: { defined: true, exists: false, count: 0, message: "Dossier introuvable : /Users/moi/Musique (disque débranché ou dossier déplacé ?)" },
        }),
        { status: 200 },
      );
    if (path.endsWith("/api/app")) return new Response(JSON.stringify({ can_pick_folder: true }), { status: 200 });
    if (path.endsWith("/api/app/pick-folder")) return new Response(JSON.stringify({ path: "/Volumes/Disque/Sons" }), { status: 200 });
    return new Response(JSON.stringify(folderForm), { status: 200 });
  }) as unknown as typeof fetch;
  render(<SettingsFormSection />);
  const field = (await screen.findByLabelText("Dossier de musiques")) as HTMLInputElement;
  expect(await screen.findByText(/Dossier introuvable/)).toBeTruthy();
  await userEvent.click(await screen.findByRole("button", { name: "Choisir…" }));
  await waitFor(() => expect(field.value).toBe("/Volumes/Disque/Sons"));
  expect(calls.find((c) => c.url.endsWith("/pick-folder"))?.body).toEqual({ start: "/Users/moi/Musique" });
  await userEvent.click(screen.getByRole("button", { name: "Retirer" }));
  expect(field.value).toBe("");
  expect(screen.queryByRole("button", { name: "Retirer" })).toBeNull();
});
