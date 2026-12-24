import { render, screen } from "@testing-library/react";
import { MusicPicker } from "./MusicPicker";

const track = (id: string, mood: string) => ({ id, title: id, artist: "", mood, duration: 60, license: "", listen_url: `/api/music/${id}/audio` });

function mockMusic(tracks: ReturnType<typeof track>[]) {
  globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(tracks), { status: 200 })) as typeof fetch;
}

test("« Ma musique » reminds that the music must be instrumental", async () => {
  mockMusic([track("brume", "Mystère"), track("mine", "Ma musique")]);
  render(<MusicPicker value={null} fallback="none" disabled={false} onChoose={() => undefined} />);
  expect(await screen.findByText(/musique instrumentale/)).toBeTruthy();
});

test("no reminder without the user's own music", async () => {
  mockMusic([track("brume", "Mystère")]);
  render(<MusicPicker value={null} fallback="none" disabled={false} onChoose={() => undefined} />);
  await screen.findByText("brume");
  expect(screen.queryByText(/musique instrumentale/)).toBeNull();
});

test("a music of the user's folder shows the Content ID reminder once it is chosen (#150)", async () => {
  mockMusic([track("brume", "Mystère"), track("user:mon-morceau.mp3", "Ma musique")]);
  const { rerender } = render(<MusicPicker value={null} fallback="none" disabled={false} onChoose={() => undefined} />);
  await screen.findByText("user:mon-morceau.mp3");
  expect(screen.queryByText(/Content ID/)).toBeNull();
  rerender(<MusicPicker value="user:mon-morceau.mp3" fallback="none" disabled={false} onChoose={() => undefined} />);
  expect(screen.getByText(/Content ID/)).toBeTruthy();
});

test("the listen button is disabled with a note when the window cannot play the format (Ogg in Safari 15)", async () => {
  mockMusic([track("user:vieux.ogg", "Ma musique"), track("user:ok.mp3", "Ma musique")]);
  const original = HTMLMediaElement.prototype.canPlayType;
  HTMLMediaElement.prototype.canPlayType = function (type: string) {
    return type === "audio/ogg" ? "" : "maybe";
  };
  try {
    render(<MusicPicker value={null} fallback="none" disabled={false} onChoose={() => undefined} />);
    await screen.findByText("user:vieux.ogg");
    expect((screen.getByRole("button", { name: "Écouter user:vieux.ogg" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Écoute impossible dans l'app/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Écouter user:ok.mp3" }) as HTMLButtonElement).disabled).toBe(false);
  } finally {
    HTMLMediaElement.prototype.canPlayType = original;
  }
});
