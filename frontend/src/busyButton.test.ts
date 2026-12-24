/// <reference types="vite/client" />
// #463: the padding kept for the spinner of a waiting button holds the spinner and its offset.
import css from "./styles.css?raw";

const px = (selector: string, property: string): number => {
  const rule = css.split("\n").find((line) => line.startsWith(`${selector} {`));
  const found = rule?.match(new RegExp(`(?:^|[ ;{])${property}: (\\d+)px`));
  if (!found) throw new Error(`${selector} > ${property} introuvable`);
  return Number(found[1]);
};

describe("bouton en attente", () => {
  const spinner = px("button.busy:not(.link)::after", "width");

  it.each([
    ["button.busy:not(.link)", "button.busy:not(.link)::after"],
    ["button.small.busy:not(.link)", "button.small.busy:not(.link)::after"],
  ])("%s laisse la place du rond", (button, after) => {
    expect(px(button, "padding-right")).toBeGreaterThanOrEqual(spinner + px(after, "right") + 4);
  });
});
