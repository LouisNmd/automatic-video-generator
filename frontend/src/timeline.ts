/** Where we are in the voice-over: which word and which scene are being heard at time t. */

export interface Timed {
  start: number;
}

/**
 * Index of the last item that started at or before `t` (binary search), or -1 before the first one.
 * A word stays highlighted until the next one starts, so the highlight never flickers in the silences.
 */
export function activeIndex(items: readonly Timed[], t: number): number {
  let low = 0;
  let high = items.length - 1;
  let found = -1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (items[mid].start <= t) {
      found = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  return found;
}

export interface FlatWord {
  text: string;
  start: number;
  end: number;
  scene: number;
}

/** Every word of every scene, in order of time. */
export function flattenWords(scenes: { index: number; words?: { text: string; start: number; end: number }[] }[]): FlatWord[] {
  return scenes
    .flatMap((scene) => (scene.words ?? []).map((w) => ({ ...w, scene: scene.index })))
    .sort((a, b) => a.start - b.start);
}

/** "1:05" from seconds. */
export function clock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "–";
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
