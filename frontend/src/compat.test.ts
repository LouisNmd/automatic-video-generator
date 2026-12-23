/// <reference types="vite/client" />
// Floor kept on purpose (CLAUDE.md §1): the window uses the WebKit of macOS 12 Monterey (Safari 15 at least).
import styles from "./styles.css?raw";
import tokens from "./tokens.css?raw";
import ui from "./ui/ui.css?raw";

const css = tokens + styles + ui;

describe("compatibilité Safari 15 (macOS 12)", () => {
  it.each([
    ["color-mix()", /color-mix\(/],
    [":has()", /:has\(/],
    ["@container", /@container/],
    ["imbrication CSS (&)", /^\s*&/m],
    ["@layer", /@layer/],
  ])("les feuilles de style n'utilisent pas %s", (_name, pattern) => {
    expect(css).not.toMatch(pattern);
  });
});
