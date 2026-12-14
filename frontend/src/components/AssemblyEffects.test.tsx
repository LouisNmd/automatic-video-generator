import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { SceneView } from "../api/client";
import { AssemblyEffects } from "./AssemblyEffects";

const scenes = [
  { index: 0, text: "Il part." },
  { index: 1, text: "Il revient." },
  { index: 2, text: "Tout bascule." },
] as unknown as SceneView[];

const track = (id: string, mood: string, title: string) => ({
  id,
  title,
  artist: "Artiste",
  mood,
  duration: 125,
  license: "CC0-1.0",
  listen_url: `/api/music/${id}/audio`,
});
let tracks: ReturnType<typeof track>[] = [];
let saved: Record<string, unknown>[];
let current: { flash_scenes: number[]; sfx: boolean | null; sfx_default: boolean; music: string | null; music_default: string; warnings: string[]; turn_scene: number | null; scenes: number; whoosh_scenes: number[] | null; whoosh_auto: number[] };

beforeEach(() => {
  saved = [];
  tracks = [];
  current = { flash_scenes: [], sfx: null, sfx_default: true, music: null, music_default: "none", warnings: [], turn_scene: 2, scenes: 3, whoosh_scenes: null, whoosh_auto: [1, 2] };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (String(url) === "/api/music") return new Response(JSON.stringify(tracks), { status: 200 });
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { flash_scenes: number[]; sfx: boolean | null; music?: string; whoosh_scenes?: number[] | null };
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
  expect((within(list).getByLabelText(/Scène 1 : Il revient/) as HTMLInputElement).checked).toBe(false);
  await userEvent.click(within(list).getByLabelText(/Scène 1 : Il revient/));
  await waitFor(() => expect(saved[1]).toEqual({ flash_scenes: [2, 1], sfx: null }));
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

describe("music", () => {
  let played: string[];
  let paused: number;
  beforeEach(() => {
    played = [];
    paused = 0;
    tracks = [track("brume", "Mystère", "Brume"), track("orage", "Tension", "Orage"), track("aube", "Mystère", "Aube")];
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
      played.push(this.getAttribute("src") ?? this.src);
      return Promise.resolve();
    });
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {
      paused += 1;
    });
  });
  afterEach(() => vi.restoreAllMocks());

  test("the tracks are grouped by mood, with « Aucune musique » chosen when the default is none", async () => {
    open();
    const mystery = await screen.findByRole("group", { name: "Mystère" });
    expect(within(mystery).getAllByRole("radio")).toHaveLength(2);
    expect(within(screen.getByRole("group", { name: "Tension" })).getAllByRole("radio")).toHaveLength(1);
    expect((screen.getByLabelText("Aucune musique") as HTMLInputElement).checked).toBe(true);
  });

  test("the default track is shown as chosen, and choosing another one saves it for the video", async () => {
    current.music_default = "orage";
    open();
    expect(((await screen.findByLabelText(/^Orage/)) as HTMLInputElement).checked).toBe(true);
    await userEvent.click(screen.getByLabelText(/^Brume/));
    await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: null, music: "brume" }]));
    expect(((await screen.findByLabelText(/^Brume/)) as HTMLInputElement).checked).toBe(true);
  });

  test("« Aucune musique » is saved as none", async () => {
    current.music = "brume";
    open();
    await userEvent.click(await screen.findByLabelText("Aucune musique"));
    await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: null, music: "none" }]));
  });

  test("changing another choice does not send the music", async () => {
    current.music = "brume";
    open();
    await userEvent.click(await screen.findByLabelText(/Habillage sonore/));
    await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: false }]));
  });

  test("only one track plays at a time, and the same button stops it", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Écouter Brume" }));
    await waitFor(() => expect(played).toHaveLength(1));
    expect(played[0]).toContain("/api/music/brume/audio");
    await userEvent.click(screen.getByRole("button", { name: "Écouter Orage" }));
    await waitFor(() => expect(played).toHaveLength(2));
    expect(played[1]).toContain("/api/music/orage/audio");
    expect(paused).toBeGreaterThanOrEqual(2);
    expect(screen.queryByRole("button", { name: "Arrêter Brume" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Arrêter Orage" }));
    expect(screen.getByRole("button", { name: "Écouter Orage" })).toBeTruthy();
  });

  test("an empty catalogue says so, without error", async () => {
    tracks = [];
    open();
    expect(await screen.findByText("Aucune musique disponible.")).toBeTruthy();
    expect(screen.getByLabelText("Aucune musique")).toBeTruthy();
  });
});

test("the title on screen is off by default and is sent alone when ticked", async () => {
  open();
  const box = (await screen.findByLabelText(/Titre à l'écran/)) as HTMLInputElement;
  expect(box.checked).toBe(false);
  await userEvent.click(box);
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toEqual({ flash_scenes: [], sfx: null, title: true });
});

test("the first scene cannot take a flash: the opening has no fade-in", async () => {
  open();
  await userEvent.click(await screen.findByLabelText(/Flash\s+blanc/));
  const list = await screen.findByLabelText("Scènes avec un flash");
  const first = within(list).getAllByRole("checkbox")[0] as HTMLInputElement;
  expect(first.disabled).toBe(true);
  expect(screen.getByText(/pas de flash sur la première image/)).toBeTruthy();
});

test("the warning about removed flashes is shown next to the flash choice", async () => {
  current.warnings = ["flashs retirés en scènes 4, 5 : pas plus de 3 flashs par seconde"];
  open();
  expect(await screen.findByText(/pas plus de 3 flashs par seconde/)).toBeTruthy();
});

test("no warning, no warning text", async () => {
  open();
  await screen.findByLabelText(/Flash\s+blanc/);
  expect(screen.queryByText(/flashs par seconde/)).toBeNull();
});

test("whooshes are automatic by default; choosing the cuts ticks the proposal first (#158)", async () => {
  open();
  const automatic = (await screen.findByLabelText(/Automatique \(aux changements d'étape du récit\)/)) as HTMLInputElement;
  expect(automatic.checked).toBe(true);
  expect(screen.queryByLabelText("Scènes précédées d'un whoosh")).toBeNull();
  await userEvent.click(screen.getByLabelText("Choisir les coupes"));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: null, whoosh_scenes: [1, 2] }]));
  const list = await screen.findByLabelText("Scènes précédées d'un whoosh");
  expect((within(list).getByLabelText(/Whoosh avant la scène 1 : Il revient/) as HTMLInputElement).checked).toBe(true);
  expect(within(list).queryByLabelText(/Whoosh avant la scène 0/)).toBeNull();
  expect(screen.getByText("Un whoosh coché est toujours gardé, même au-delà de 8 bruitages.")).toBeTruthy();
});

test("ticking and unticking a cut saves the list; the link goes back to automatic with null (#158)", async () => {
  current = { ...current, whoosh_scenes: [1, 2] };
  open();
  const list = await screen.findByLabelText("Scènes précédées d'un whoosh");
  await userEvent.click(within(list).getByLabelText(/Whoosh avant la scène 2/));
  await waitFor(() => expect(saved.at(-1)).toEqual({ flash_scenes: [], sfx: null, whoosh_scenes: [1] }));
  await userEvent.click(within(await screen.findByLabelText("Scènes précédées d'un whoosh")).getByLabelText(/Whoosh avant la scène 2/));
  await waitFor(() => expect(saved.at(-1)).toEqual({ flash_scenes: [], sfx: null, whoosh_scenes: [1, 2] }));
  await userEvent.click(screen.getByRole("button", { name: "Revenir à l'automatique" }));
  await waitFor(() => expect(saved.at(-1)).toEqual({ flash_scenes: [], sfx: null, whoosh_scenes: null }));
  await waitFor(() => expect(screen.queryByLabelText("Scènes précédées d'un whoosh")).toBeNull());
});

test("other choices never mention the whooshes, and the block is disabled without the sound design (#158)", async () => {
  current = { ...current, sfx: false, whoosh_scenes: [2] };
  open();
  expect(await screen.findByText(/Cochez « Habillage sonore » pour choisir les whooshs/)).toBeTruthy();
  const choose = screen.getByLabelText("Choisir les coupes") as HTMLInputElement;
  expect(choose.matches(":disabled")).toBe(true);
  await userEvent.click(screen.getByLabelText(/Habillage sonore/));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: true }]));
  expect("whoosh_scenes" in saved[0]).toBe(false);
});
