import { CAMERA_LABELS } from "./labels";
import { PART_STATUS_TEXT } from "./shared/board";
import { STAGE_STATUS_TEXT } from "./features/runs/Stepper";
import { STEP_LABELS } from "./format";

// The text of the « Vidéo » page (#237): in French, with « vous », and without file names, options or setting names.
const sources = import.meta.glob(
  ["./features/**/*.{ts,tsx}", "./shared/**/*.{ts,tsx}", "./pages/**/*.tsx", "!./**/*.test.{ts,tsx}"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

/** What a person reads in a file: quoted strings, template strings and the text between tags. */
function visibleTexts(code: string): string[] {
  const withoutComments = code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  const found: string[] = [];
  for (const match of withoutComments.matchAll(/"([^"\n]*)"|`([^`\n]*)`|>([^<>{}\n]+)</g)) {
    found.push(match[1] ?? match[2] ?? match[3] ?? "");
  }
  return found.filter((text) => /\p{L}{3}/u.test(text) && /\s/.test(text.trim()));
}

const FORBIDDEN: [string, RegExp][] = [
  ["option de commande", /(^|\s)--[a-z]{3}/],
  ["nom de fichier technique", /\b[\w-]+\.(json|jsonl|mp4|mp3|ass|yaml)\b/],
  ["« run »", /\b(ce|un|le|du|sur) run\b/i],
  ["tutoiement", /(?<![\p{L}])(clique|tu peux|tu veux|tu lanceras|ton|tes|ta)(?![\p{L}])/iu], // \b cuts « êtes » in two
  ["accord entre parenthèses", /\w\(s\)/],
];

describe("textes de la page Vidéo", () => {
  it("le contrôle lit bien les fichiers et reconnaît les motifs refusés", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(15);
    expect(Object.keys(sources).some((file) => file.endsWith(".test.tsx"))).toBe(false);
    const sample = visibleTexts('<p>Clique sur ce run avec --accept-factcheck et manifest.json (s)</p> const x = "Vous pouvez y revenir ici";');
    const hits = FORBIDDEN.filter(([, pattern]) => sample.some((text) => pattern.test(text))).map(([name]) => name);
    expect(hits).toEqual(["option de commande", "nom de fichier technique", "« run »", "tutoiement"]);
  });

  it("ne contiennent ni option technique, ni nom de fichier, ni tutoiement", () => {
    const problems: string[] = [];
    for (const [file, code] of Object.entries(sources)) {
      for (const text of visibleTexts(code)) {
        for (const [name, pattern] of FORBIDDEN) {
          if (pattern.test(text)) problems.push(`${file} : ${name} dans « ${text} »`);
        }
      }
    }
    expect(problems).toEqual([]);
  });
});

describe("libellés", () => {
  it("chaque mouvement de caméra possible a un libellé français", () => {
    for (const move of ["in", "out", "left", "right", "none", "static", "slow_push_in", "slow_pull_out", "slow_pan", "crash_zoom"]) {
      expect(CAMERA_LABELS[move], move).toBeTruthy();
    }
  });

  it("chaque état d'étape et de partie a un libellé", () => {
    for (const status of ["locked", "ready", "running", "failed", "to_validate", "validated", "stale", "skipped"]) {
      expect(STAGE_STATUS_TEXT[status], `étape ${status}`).toBeTruthy();
      expect(PART_STATUS_TEXT[status], `partie ${status}`).toBeTruthy();
    }
  });

  it("les étapes qui coûtent ont un nom lisible", () => {
    for (const step of ["script", "factcheck", "voice", "visuals", "clips"]) expect(STEP_LABELS[step], step).toBeTruthy();
  });
});
