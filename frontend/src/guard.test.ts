/// <reference types="vite/client" />
// The charter holds (#411, docs/charte-graphique.md): controls and dialogs come from src/ui, colours from tokens.
import styles from "./styles.css?raw";
import tokens from "./tokens.css?raw";
import ui from "./ui/ui.css?raw";

const sources = import.meta.glob("./**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

const RULES: [string, RegExp][] = [
  ["<button", /<button\b/],
  ["<input", /<input\b/],
  ["<select", /<select\b/],
  ["<textarea", /<textarea\b/],
  ['role="dialog"', /(?<!\[)role=["']dialog["']/],
  ["couleur en dur", /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|\brgba?\(/],
];

/** Kept by hand on purpose: what, where, why. */
const EXCEPTIONS: { file: string; match: RegExp; why: string }[] = [
  {
    file: "./features/scenes/Engine2DPanel.tsx",
    match: /<button\b(?=[\s\S]{0,200}?mark-dot)/g,
    why: "a mark placed on a picture: a dot of 1rem, not a button of the app",
  },
];

/** Comments quote tickets (« #363 ») and tags: they are not what the screen shows. */
const code = (source: string) => source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "$1");

function broken(file: string): string[] {
  let text = code(sources[file]);
  for (const e of EXCEPTIONS) if (e.file === file) text = text.replace(e.match, "");
  return RULES.filter(([, pattern]) => pattern.test(text)).map(([name]) => name);
}

const screens = Object.keys(sources).filter((f) => !f.startsWith("./ui/") && !f.endsWith(".test.tsx"));

describe("charte graphique", () => {
  it("les écrans n'écrivent ni contrôle, ni fenêtre, ni couleur à la main", () => {
    expect(screens.filter((f) => broken(f).length).map((f) => `${f} : ${broken(f).join(", ")}`)).toEqual([]);
  });

  it("chaque exception sert encore et dit pourquoi", () => {
    for (const e of EXCEPTIONS) {
      expect(code(sources[e.file]).match(e.match)).not.toBeNull();
      expect(e.why).not.toBe("");
    }
  });

  const sheets = code(styles + ui);

  it("les couleurs ne s'écrivent que dans tokens.css", () => {
    expect(sheets.match(/#(?:[0-9a-fA-F]{3}){1,2}\b|\brgba?\(|:\s*(?:white|black)\b/g)).toBeNull();
    expect(code(tokens).replace(/:root\s*{[^}]*}/g, "")).not.toMatch(/#[0-9a-fA-F]{3}|rgba?\(/);
  });

  it("les tailles de texte et les rayons sont ceux de la charte", () => {
    const sizes = [...(sheets + code(tokens)).matchAll(/font-size:\s*([^;}]+)/g)].map((m) => m[1].trim());
    expect(sizes.filter((v) => !["12px", "13px", "15px", "20px"].includes(v))).toEqual([]);
    const radii = [...sheets.matchAll(/border-radius:\s*([^;}]+)/g)].flatMap((m) => m[1].trim().split(/\s+/));
    expect(radii.filter((v) => !["0", "4px", "6px", "999px"].includes(v))).toEqual([]);
  });

  it("un bouton ne jette pas la promesse de son clic (#437)", () => {
    // `() => void save()` hides the wait from `Button`: no spinner, and a second click is possible.
    const dropped = /(?:onClick(?:=\{|: )|search=\{|keep=\{|recheck=\{|onResume=\{|onAsk=\{)[^\n]*?=>\s*void [a-zA-Z(]/;
    expect(screens.filter((f) => dropped.test(code(sources[f])))).toEqual([]);
  });

  it("les niveaux sont nommés, et les fenêtres couvrent les menus, la barre et le contenu (#439)", () => {
    const written = [...code(styles + ui).matchAll(/z-index:\s*([^;}]+)/g)].map((m) => m[1].trim());
    expect(written.filter((v) => !/^var\(--z-(content|bar|menu|modal)\)$/.test(v))).toEqual([]);
    expect(screens.filter((f) => /zIndex/.test(code(sources[f])))).toEqual([]);
    const level = (name: string) => Number(new RegExp(`--z-${name}:\\s*(\\d+)`).exec(tokens)?.[1]);
    const levels = ["content", "bar", "menu", "modal"].map(level);
    expect(levels).toEqual([...levels].sort((a, b) => a - b));
    expect(new Set(levels).size).toBe(4);
  });
});
