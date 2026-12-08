import { formatDate, STEP_ORDER } from "./format";

test("steps follow the pipeline order", () => {
  expect(STEP_ORDER).toEqual(["script", "factcheck", "voice", "visuals", "captions", "clips", "assemble"]);
});

test("dates are shown in French and unreadable ones as written", () => {
  expect(formatDate("2026-12-01T10:05:00")).toMatch(/déc\.? 2026/);
  expect(formatDate("pas une date")).toBe("pas une date");
  expect(formatDate(null)).toBe("");
});
