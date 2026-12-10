import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { SceneView } from "../api/client";
import { AssemblyEffects } from "./AssemblyEffects";

const scenes = [
  { index: 0, text: "Il part." },
  { index: 1, text: "Il revient." },
  { index: 2, text: "Tout bascule." },
] as unknown as SceneView[];

let saved: Record<string, unknown>[];
let current: { flash_scenes: number[]; sfx: boolean | null; sfx_default: boolean; turn_scene: number | null; scenes: number };

beforeEach(() => {
  saved = [];
  current = { flash_scenes: [], sfx: null, sfx_default: true, turn_scene: 2, scenes: 3 };
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { flash_scenes: number[]; sfx: boolean | null };
      saved.push(body);
      current = { ...current, ...body };
    }
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
});

afterEach(() => cleanup());

const open = () => render(<AssemblyEffects run="20261208_roi" scenes={scenes} disabled={false} />);

test("the white flash is off by default and no scene is listed", async () => {
  open();
  const flash = (await screen.findByLabelText(/Flash\s+blanc/)) as HTMLInputElement;
  expect(flash.checked).toBe(false);
  expect(screen.queryByLabelText("Scènes avec un flash")).toBeNull();
});

test("ticking the flash proposes the first scene of the turn, and the list changes it", async () => {
  open();
  await userEvent.click(await screen.findByLabelText(/Flash\s+blanc/));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [2], sfx: null }]));
  const list = await screen.findByLabelText("Scènes avec un flash");
  expect((within(list).getByLabelText(/Scène 2 : Tout bascule/) as HTMLInputElement).checked).toBe(true);
  expect((within(list).getByLabelText(/Scène 0 : Il part/) as HTMLInputElement).checked).toBe(false);
  await userEvent.click(within(list).getByLabelText(/Scène 0 : Il part/));
  await waitFor(() => expect(saved[1]).toEqual({ flash_scenes: [2, 0], sfx: null }));
  expect(await screen.findByText(/s'appliquent au prochain « Assembler »/)).toBeTruthy();
});

test("unticking the flash removes every flash scene", async () => {
  current.flash_scenes = [1, 2];
  open();
  await userEvent.click(await screen.findByLabelText(/Flash\s+blanc/));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: null }]));
});

test("the sound design follows the general setting until this video chooses", async () => {
  current.sfx_default = false;
  open();
  const sound = (await screen.findByLabelText(/Habillage sonore/)) as HTMLInputElement;
  expect(sound.checked).toBe(false);
  expect(screen.getByText(/réglage général/)).toBeTruthy();
  await userEvent.click(sound);
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: true }]));
  expect(await screen.findByText(/choix pour cette vidéo/)).toBeTruthy();
});

test("the sound design is on when the setting is on", async () => {
  open();
  expect(((await screen.findByLabelText(/Habillage sonore/)) as HTMLInputElement).checked).toBe(true);
});
