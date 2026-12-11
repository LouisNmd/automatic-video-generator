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
