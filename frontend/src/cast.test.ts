import { expect, test } from "vitest";
import stage from "./pages/run/CastStage.tsx?raw";
import css from "./styles.css?raw";

// A character drawn in 9:16 was cut to a square (#371).
test("a character image is shown whole, in the same 9:16 frame for its three states", () => {
  const rules = css.split("\n").filter((line) => /\.cast-(member|frame)/.test(line) && line.includes("{"));
  expect(rules.join("\n")).not.toMatch(/object-fit: cover|height: \d/);
  expect(rules.join("\n")).toContain("aspect-ratio: 9 / 16");
  expect(rules.join("\n")).toContain("object-fit: contain");
  expect(stage.match(/className="cast-frame/g)).toHaveLength(3);
  expect(stage).toContain("<ImageLoading");
});
