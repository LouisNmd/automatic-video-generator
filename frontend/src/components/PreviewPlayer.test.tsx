import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail, SceneView } from "../api/client";
import { PreviewPlayer, sceneAt } from "./PreviewPlayer";

const scene = (index: number, start: number, extra: Partial<SceneView> = {}): SceneView =>
  ({
    index,
    text: `Texte ${index + 1}`,
    start,
    duration: 3,
    emphasis: "roi",
    words: [
      { text: "Le", start, end: start + 0.5 },
      { text: "roi,", start: start + 0.5, end: start + 1 },
      { text: "mort.", start: start + 1, end: start + 2 },
    ],
    image: { path: `visuals/scene_0${index}.png`, version: "a" },
    ...extra,
  }) as unknown as SceneView;

const detail = (scenes: SceneView[], voice: unknown = { path: "voice.mp3", version: "v1" }): RunDetail =>
  ({ id: "r1", scenes, voice, stages: [] }) as unknown as RunDetail;

const four = () => [scene(0, 0), scene(1, 3), scene(2, 6), scene(3, 9)];

let time = 0;
let paused = true;
beforeEach(() => {
  time = 0;
  paused = true;
  globalThis.fetch = vi.fn() as unknown as typeof fetch;
  Object.defineProperty(HTMLMediaElement.prototype, "currentTime", { configurable: true, get: () => time, set: (v: number) => (time = v) });
  Object.defineProperty(HTMLMediaElement.prototype, "readyState", { configurable: true, get: () => 4 });
  Object.defineProperty(HTMLMediaElement.prototype, "paused", { configurable: true, get: () => paused });
  HTMLMediaElement.prototype.play = vi.fn(async function (this: HTMLMediaElement) {
    paused = false;
    this.dispatchEvent(new Event("play"));
  });
  HTMLMediaElement.prototype.pause = vi.fn(function (this: HTMLMediaElement) {
    paused = true;
    this.dispatchEvent(new Event("pause"));
  });
});
afterEach(cleanup);

describe("sceneAt", () => {
  it("gives the scene being said, exactly on a cut and at the end", () => {
    const scenes = four();
    expect(sceneAt(scenes, 0)?.index).toBe(0);
    expect(sceneAt(scenes, 2.99)?.index).toBe(0);
    expect(sceneAt(scenes, 3)?.index).toBe(1);
    expect(sceneAt(scenes, 11.99)?.index).toBe(3);
    expect(sceneAt(scenes, 99)?.index).toBe(3);
  });
});

describe("PreviewPlayer", () => {
  it("says what the preview is, starts nothing paid and calls no API", () => {
    render(<PreviewPlayer run="r1" detail={detail(four())} />);
    expect(screen.getByText("Aperçu : images fixes, sans animation, musique ni bruitages.")).toBeTruthy();
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("goes to a scene when its segment is clicked and shows its image and words", async () => {
    render(<PreviewPlayer run="r1" detail={detail(four())} />);
    await userEvent.click(screen.getByRole("button", { name: "Aller à la scène 3" }));
    expect(time).toBe(6);
    expect(screen.getByAltText("Image de la scène 3")).toBeTruthy();
    expect(screen.getByText("roi,").className).toContain("word-key");
  });

  it("shows the text in place of a missing image", () => {
    render(<PreviewPlayer run="r1" detail={detail([scene(0, 0, { image: null } as Partial<SceneView>)])} />);
    expect(screen.getByRole("img", { name: /manquante/ }).textContent).toBe("Texte 1");
  });

  it("plays only the scene and its neighbours at the edges of the video", () => {
    const first = render(<PreviewPlayer run="r1" detail={detail(four())} from={0} to={1} />);
    expect(screen.getAllByRole("button", { name: /^Aller à la scène/ })).toHaveLength(2);
    first.unmount();
    render(<PreviewPlayer run="r1" detail={detail(four())} from={2} to={3} />);
    expect(screen.getByRole("button", { name: "Aller à la scène 3" })).toBeTruthy();
    expect(time).toBe(6);
  });

  it("follows the audio clock, tells the strip which scene is shown, and stops at the end of the range", async () => {
    const seen: number[] = [];
    render(<PreviewPlayer run="r1" detail={detail(four())} from={0} to={1} onScene={(i) => seen.push(i)} />);
    await userEvent.click(screen.getByRole("button", { name: "Lire" }));
    time = 3.2;
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
    });
    expect(seen).toContain(1);
    time = 6.1;
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
    });
    expect(paused).toBe(true);
  });

  it("warns when the voice is to be redone, and says so when there is no voice", () => {
    const stale = render(<PreviewPlayer run="r1" detail={detail(four())} voiceStale="La voix est à refaire : l'aperçu joue l'ancienne voix." />);
    expect(screen.getByText(/joue l'ancienne voix/)).toBeTruthy();
    stale.unmount();
    render(<PreviewPlayer run="r1" detail={detail(four(), null)} />);
    expect(screen.getByText(/Pas encore de voix/)).toBeTruthy();
  });

  it("goes back to the start of the range when the voice is redone while it plays", () => {
    const view = render(<PreviewPlayer run="r1" detail={detail(four())} from={1} />);
    fireEvent(screen.getByRole("button", { name: "Aller à la scène 3" }), new MouseEvent("click", { bubbles: true }));
    expect(time).toBe(6);
    view.rerender(<PreviewPlayer run="r1" detail={detail(four(), { path: "voice.mp3", version: "v2" })} from={1} />);
    expect(time).toBe(3);
  });
});
