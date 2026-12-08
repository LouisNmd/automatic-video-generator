import { activeIndex, clock, flattenWords } from "./timeline";

const words = flattenWords([
  { index: 1, words: [{ text: "deux", start: 1.0, end: 1.3 }] },
  { index: 0, words: [{ text: "Le", start: 0, end: 0.2 }, { text: "roi", start: 0.3, end: 0.6 }] },
]);

test("words are flattened in time order with their scene", () => {
  expect(words.map((w) => `${w.scene}:${w.text}`)).toEqual(["0:Le", "0:roi", "1:deux"]);
});

test("the active word is the last one that started", () => {
  expect(activeIndex(words, -0.1)).toBe(-1);
  expect(activeIndex(words, 0)).toBe(0);
  expect(activeIndex(words, 0.25)).toBe(0); // silence between two words: still the previous one
  expect(activeIndex(words, 0.3)).toBe(1);
  expect(activeIndex(words, 5)).toBe(2);
  expect(activeIndex([], 1)).toBe(-1);
});

test("clock", () => {
  expect(clock(65.4)).toBe("1:05");
  expect(clock(null)).toBe("–");
});
