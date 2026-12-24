import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import css from "../styles.css?raw";
import { LogView } from "./LogView";

const lines = (n: number) => Array.from({ length: n }, (_, i) => ({ level: "INFO", message: `ligne ${i}` }));

afterEach(cleanup);

/** jsdom computes no layout: the sizes of the box are given. */
function sized(el: Element) {
  Object.defineProperty(el, "scrollHeight", { configurable: true, get: () => 1000 });
  Object.defineProperty(el, "clientHeight", { configurable: true, get: () => 200 });
}

test("the log follows the new lines, and leaves alone someone reading higher up", () => {
  const view = render(<LogView lines={lines(2)} />);
  const box = view.container.querySelector("pre")!;
  sized(box);
  view.rerender(<LogView lines={lines(3)} />);
  expect(box.scrollTop).toBe(1000);

  box.scrollTop = 100;
  fireEvent.scroll(box);
  view.rerender(<LogView lines={lines(4)} />);
  expect(box.scrollTop).toBe(100);

  fireEvent.click(screen.getByRole("button", { name: "Aller à la fin du journal" }));
  expect(box.scrollTop).toBe(1000);
  expect(screen.queryByRole("button", { name: "Aller à la fin du journal" })).toBeNull();
});

test("a long line wraps and the last one stays above the scrollbar", () => {
  const rule = /\.log \{([^}]*)\}/.exec(css)![1];
  expect(rule).toContain("white-space: pre-wrap");
  expect(rule).toContain("padding: 0.5rem 0.5rem 1.25rem");
});
