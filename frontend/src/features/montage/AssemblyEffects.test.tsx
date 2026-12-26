import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AssemblyEffects } from "./AssemblyEffects";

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
let current: { music: string | null; music_default: string };

beforeEach(() => {
  saved = [];
  tracks = [];
  current = { music: null, music_default: "none" };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (String(url) === "/api/music") return new Response(JSON.stringify(tracks), { status: 200 });
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { music?: string; pauses?: string };
      saved.push(body);
      current = { ...current, ...body };
    }
    return new Response(JSON.stringify(current), { status: 200 });
  }) as typeof fetch;
});

afterEach(() => cleanup());

const open = () => render(<AssemblyEffects run="20261208_roi" disabled={false} />);

test("no flash, transition nor sound design is left to choose (#285, #517)", async () => {
  open();
  await screen.findByLabelText("Aucune musique");
  expect(screen.queryByLabelText(/Habillage sonore/)).toBeNull();
  expect(document.body.textContent).not.toMatch(/flash|transition|zoom|whoosh|impact/i);
});

test("a saved choice says when it applies", async () => {
  open();
  await userEvent.click(await screen.findByRole("radio", { name: "Longues" }));
  expect(await screen.findByText(/s'appliquent au prochain « Assembler »/)).toBeTruthy();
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
    await waitFor(() => expect(saved).toEqual([{ music: "brume" }]));
    expect(((await screen.findByLabelText(/^Brume/)) as HTMLInputElement).checked).toBe(true);
  });

  test("« Aucune musique » is saved as none", async () => {
    current.music = "brume";
    open();
    await userEvent.click(await screen.findByLabelText("Aucune musique"));
    await waitFor(() => expect(saved).toEqual([{ music: "none" }]));
  });

  test("changing another choice does not send the music", async () => {
    current.music = "brume";
    open();
    await userEvent.click(await screen.findByRole("radio", { name: "Normales" }));
    await waitFor(() => expect(saved).toEqual([{ pauses: "normal" }]));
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


test("the pauses are chosen here and the length is the one the server gives (#498)", async () => {
  current = { ...current, ...{ pauses: "none", duration_seconds: 97, pause_seconds: 0 } };
  open();
  expect(((await screen.findByRole("radio", { name: "Aucune" })) as HTMLInputElement).checked).toBe(true);
  expect(screen.getByText(/Durée de la vidéo : 1 min 37, dont 0 s de pauses/)).toBeTruthy();
  await userEvent.click(screen.getByRole("radio", { name: "Normales" }));
  await waitFor(() => expect(saved).toEqual([{ pauses: "normal" }]));
});

test("the reading speeds offered come from the server, with one line for the fast passages (#530)", async () => {
  current = { ...current, speed: 1.15, speed_choices: [1, 1.05, 1.1, 1.15, 1.2], voice_speed: 1, fast_groups: 6 } as never;
  open();
  expect(((await screen.findByRole("radio", { name: "1,15" })) as HTMLInputElement).checked).toBe(true);
  expect(screen.getByText(/6 passages se lisent vite/)).toBeTruthy();
  await userEvent.click(screen.getByRole("radio", { name: "1,2" }));
  await waitFor(() => expect(saved).toEqual([{ speed: 1.2 }]));
});
