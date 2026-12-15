/// <reference types="vite/client" />
// Floor kept on purpose (CLAUDE.md §1): the window uses the WebKit of macOS 12 Monterey (Safari 15 at least).
import css from "./styles.css?raw";

describe("compatibilité Safari 15 (macOS 12)", () => {
  it.each([
    ["color-mix()", /color-mix\(/],
    [":has()", /:has\(/],
    ["@container", /@container/],
    ["imbrication CSS (&)", /^\s*&/m],
    ["@layer", /@layer/],
  ])("styles.css n'utilise pas %s", (_name, pattern) => {
    expect(css).not.toMatch(pattern);
  });
});
