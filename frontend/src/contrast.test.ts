/// <reference types="vite/client" />

import css from "./tokens.css?raw";

/** The custom properties of a block of declarations. */
function vars(block: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const m of block.matchAll(/(--[a-z-]+):\s*(#[0-9a-fA-F]{6})/g)) out[m[1]] = m[2];
  return out;
}

const root = css.match(/:root\s*{([^}]*)}/)?.[1] ?? "";
const dark = css.match(/prefers-color-scheme:\s*dark\)\s*{\s*:root\s*{([^}]*)}/)?.[1] ?? "";
const light = vars(root);
const night = { ...light, ...vars(dark) };

function luminance(hex: string): number {
  const channel = (i: number) => {
    const v = parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2);
}
const ratio = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

describe.each([
  ["clair", light],
  ["sombre", night],
])("contrastes du mode %s", (_name, theme) => {
  test.each(["--ok", "--warn", "--err", "--accent-text", "--muted", "--text"])("%s lisible sur le fond et les panneaux", (name) => {
    expect(ratio(theme[name], theme["--panel"])).toBeGreaterThanOrEqual(4.5);
    expect(ratio(theme[name], theme["--bg"])).toBeGreaterThanOrEqual(4.5);
  });
  test.each([
    ["--text", "--side"],
    ["--accent-text", "--accent-soft"],
    ["--ok", "--ok-soft"],
    ["--warn", "--warn-soft"],
    ["--on-accent", "--accent"],
    ["--on-accent", "--err"],
    ["--on-ok", "--ok"],
  ])("%s lisible sur %s", (text, background) => {
    expect(ratio(theme[text], theme[background])).toBeGreaterThanOrEqual(4.5);
  });
  test.each(["--panel", "--field", "--bg"])("la bordure des champs se voit sur %s", (name) => {
    expect(ratio(theme["--field-line"], theme[name])).toBeGreaterThanOrEqual(3);
  });
  test.each(["--text", "--muted"])("%s lisible dans un champ (saisie et texte indicatif)", (name) => {
    expect(ratio(theme[name], theme["--field"])).toBeGreaterThanOrEqual(4.5);
  });
});
