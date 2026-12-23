/// <reference types="vite/client" />
// The charter holds (#411, docs/charte-graphique.md): controls and dialogs come from src/ui, colours from tokens.
import css from "./styles.css?raw";

const sources = import.meta.glob("./**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

const RULES: [string, RegExp][] = [
  ["<button", /<button\b/],
  ["<input", /<input\b/],
  ["<select", /<select\b/],
  ["<textarea", /<textarea\b/],
  ['role="dialog"', /role=["']dialog["']/],
  ["couleur en dur", /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|\brgba?\(/],
];

/** Kept by hand on purpose: what, where, why. */
const EXCEPTIONS: { file: string; match: RegExp; why: string }[] = [
  {
    file: "./components/Engine2DPanel.tsx",
    match: /<button\b(?=[\s\S]{0,200}?mark-dot)/g,
    why: "a mark placed on a picture: a dot of 1rem, not a button of the app",
  },
];

/** Not migrated yet (#412, #413). This list only shrinks: a file that is clean must leave it. */
const NOT_MIGRATED: string[] = [
  "./components/AlertsButton.tsx",
  "./components/AmbienceBlock.tsx",
  "./components/ArchivePanel.tsx",
  "./components/AssemblyEffects.tsx",
  "./components/BalancesBlock.tsx",
  "./components/BeamBoard.tsx",
  "./components/Editors.tsx",
  "./components/Effects.tsx",
  "./components/Engine2DPanel.tsx",
  "./components/FactcheckPanel.tsx",
  "./components/HistoryClear.tsx",
  "./components/HookPanel.tsx",
  "./components/ImageVersions.tsx",
  "./components/JobPanel.tsx",
  "./components/LayersReview.tsx",
  "./components/LogView.tsx",
  "./components/MonthlyCostsChart.tsx",
  "./components/MusicPicker.tsx",
  "./components/MusicSection.tsx",
  "./components/PreviewPlayer.tsx",
  "./components/ProofreadingPanel.tsx",
  "./components/PublishKit.tsx",
  "./components/PublishTexts.tsx",
  "./components/ResultsBlock.tsx",
  "./components/RewritePanel.tsx",
  "./components/SceneBoard.tsx",
  "./components/ScenePlan.tsx",
  "./components/SceneStructure.tsx",
  "./components/ScriptReader.tsx",
  "./components/Stepper.tsx",
  "./components/UpdateBanner.tsx",
  "./components/VoiceImpactNotice.tsx",
  "./pages/CostsPage.tsx",
  "./pages/InstallSection.tsx",
  "./pages/KeysSection.tsx",
  "./pages/NewVideoPage.tsx",
  "./pages/ResultsPage.tsx",
  "./pages/RunsPage.tsx",
  "./pages/SettingsFormSection.tsx",
  "./pages/SettingsPage.tsx",
  "./pages/StatsSection.tsx",
  "./pages/UpdateSection.tsx",
  "./pages/VoicesPage.tsx",
  "./pages/WorkdirPicker.tsx",
  "./pages/run/ActionBar.tsx",
  "./pages/run/AssembleStage.tsx",
  "./pages/run/CastStage.tsx",
  "./pages/run/MoodStage.tsx",
  "./pages/run/RunHeader.tsx",
  "./pages/run/ScenesStage.tsx",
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
    const found = screens.filter((f) => !NOT_MIGRATED.includes(f) && broken(f).length).map((f) => `${f} : ${broken(f).join(", ")}`);
    expect(found).toEqual([]);
  });

  it("la liste des fichiers à migrer ne garde aucun fichier déjà propre", () => {
    expect(NOT_MIGRATED.filter((f) => !(f in sources) || !broken(f).length)).toEqual([]);
  });

  it("chaque exception sert encore et dit pourquoi", () => {
    for (const e of EXCEPTIONS) {
      expect(code(sources[e.file]).match(e.match)).not.toBeNull();
      expect(e.why).not.toBe("");
    }
  });

  it("styles.css ne met de couleur que dans les jetons", () => {
    const rules = code(css).replace(/:root\s*{[^}]*}/g, "");
    expect(rules.match(/#(?:[0-9a-fA-F]{3}){1,2}\b|\brgba?\(|:\s*(?:white|black)\b/g)).toBeNull();
  });
});
