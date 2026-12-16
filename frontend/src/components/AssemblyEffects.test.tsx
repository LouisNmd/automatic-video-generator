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

test("without a flash, the summary says so and offers the turn, which saves it", async () => {
  open();
  expect(await screen.findByText(/Aucun flash blanc/)).toBeTruthy();
  expect(screen.queryByLabelText("Scènes avec un flash")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Ajouter un flash sur le retournement \(scène 3\)/ }));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [2], sfx: null }]));
  expect(await screen.findByText(/s'appliquent au prochain « Assembler »/)).toBeTruthy();
});

test("the flashes and whooshes are read here, each scene number opens the scene (#230)", async () => {
  current = { ...current, flash_scenes: [1, 2], whoosh_scenes: null, whoosh_auto: [1, 2] };
  const opened: number[] = [];
  render(<AssemblyEffects run="20261208_roi" scenes={scenes} disabled={false} onOpenScene={(i) => opened.push(i)} />);
  const summary = await screen.findByLabelText("Flashs et whooshs");
  expect(summary.textContent).toContain("2 flashs blancs : scènes 2 et 3.");
  expect(summary.textContent).toContain("2 whooshs (automatique) : scènes 2 et 3.");
  expect(screen.queryByRole("checkbox", { name: /Flash/ })).toBeNull();
  await userEvent.click(within(summary).getAllByRole("button", { name: "3" })[0]);
  expect(opened).toEqual([2]);
  expect(saved).toEqual([]); // reading changes nothing
});

test("the warning about removed flashes is shown with the settings", async () => {
  current.warnings = ["flashs retirés en scènes 4, 5 : pas plus de 3 flashs par seconde"];
  open();
  expect(await screen.findByText(/pas plus de 3 flashs par seconde/)).toBeTruthy();
});

test("no warning, no warning text", async () => {
  open();
  await screen.findByText(/Aucun flash blanc/);
  expect(screen.queryByText(/flashs par seconde/)).toBeNull();
});

test("chosen whooshes are said as chosen, and « Revenir à l'automatique » sends null (#158)", async () => {
  current = { ...current, whoosh_scenes: [1] };
  open();
  expect((await screen.findByLabelText("Flashs et whooshs")).textContent).toContain("1 whoosh (choisis) : scène 2.");
  await userEvent.click(screen.getByRole("button", { name: "Revenir à l'automatique" }));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: null, whoosh_scenes: null }]));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Revenir à l'automatique" })).toBeNull());
});

test("without the sound design there is no whoosh, and the sound choice never sends the whooshes (#158)", async () => {
  current = { ...current, sfx: false, whoosh_scenes: [2] };
  open();
  expect((await screen.findByLabelText("Flashs et whooshs")).textContent).toContain("Pas de whoosh : l'habillage sonore est désactivé.");
  await userEvent.click(screen.getByLabelText(/Habillage sonore/));
  await waitFor(() => expect(saved).toEqual([{ flash_scenes: [], sfx: true }]));
  expect("whoosh_scenes" in saved[0]).toBe(false);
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

  test("the chosen music and two others are shown, « Voir toutes les musiques » opens the groups by mood (#230)", async () => {
    tracks = [...tracks, track("sable", "Calme", "Sable"), track("lune", "Calme", "Lune")];
    current.music = "lune";
    open();
    await screen.findByRole("group", { name: "Musiques proposées" });
    const shown = within(screen.getByRole("group", { name: "Musiques proposées" })).getAllByRole("radio");
    expect(shown).toHaveLength(3);
    expect((screen.getByLabelText(/^Lune/) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByLabelText(/^Sable/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Voir toutes les musiques \(5\)/ }));
    expect(within(await screen.findByRole("group", { name: "Mystère" })).getAllByRole("radio")).toHaveLength(2);
    expect(screen.getByLabelText(/^Sable/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Réduire la liste" }));
    expect(screen.queryByLabelText(/^Sable/)).toBeNull();
  });

  test("« Aucune musique » is chosen when the default is none", async () => {
    open();
    expect(((await screen.findByLabelText("Aucune musique")) as HTMLInputElement).checked).toBe(true);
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

