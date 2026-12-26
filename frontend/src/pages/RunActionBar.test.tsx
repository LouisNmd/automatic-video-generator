import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type {
  ClipModelView,
  RunDetail,
  SceneView,
  StageState,
} from "../api/client";
import { ConfirmProvider } from "../shared/Confirm";
import { RunPage } from "./RunPage";

const NAMES: [string, string][] = [
  ["script", "Script"],
  ["factcheck", "Vérification"],
  ["hook", "Accroche"],
  ["voice", "Voix"],
  ["cast", "Personnages"],
  ["keyframes", "Images clés"],
  ["clips", "Animation"],
  ["assemble", "Assemblage"],
  ["publish", "Publication"],
];

/** Every stage before `at` validated, `at` in the given state, the others locked. */
function stagesAt(at: string, status: StageState["status"]): StageState[] {
  const index = NAMES.findIndex(([n]) => n === at);
  return NAMES.map(([name, label], i) => {
    const state = i < index ? "validated" : i === index ? status : "locked";
    return {
      stage: name,
      label,
      status: state,
      validated_at: null,
      detail: null,
      stale_reason: null,
      error: null,
    } as StageState;
  });
}

const part = (status: string) => ({ part: "x", status });
const scene = (
  index: number,
  clip: string,
  extra: Partial<SceneView> = {},
): SceneView =>
  ({
    index,
    text: `Texte ${index}`,
    image_kind: "generated",
    selected: true,
    duration: 3,
    states: {
      image: part("validated"),
      animation: part("ready"),
      montage: part("ready"),
    },
    clip: { status: clip },
    cost_usd: 0,
    cost_by_step: {},
    ...extra,
  }) as unknown as SceneView;

const models = [
  {
    id: "magi-2",
    label: "MAGI-2",
    key: "K",
    key_set: true,
    default: true,
    provider: "wavespeed",
    min_duration: 4,
    max_duration: 8,
    price_per_second: 0.08,
    pricing_date: "d",
    pricing_source: "s",
  },
  {
    id: "wan-3.0",
    label: "Wan 3.0",
    key: "K",
    key_set: true,
    default: false,
    provider: "wavespeed",
    min_duration: 4,
    max_duration: 8,
    price_per_second: 0.05,
    pricing_date: "d",
    pricing_source: "s",
  },
] as unknown as ClipModelView[];

const make = (
  stages: StageState[],
  scenes: SceneView[] = [],
  extra: Partial<RunDetail> = {},
): RunDetail =>
  ({
    id: "r1",
    topic: "t",
    title: "T",
    steps: {},
    stages,
    published: [],
    locked: false,
    cost_usd: 0,
    version: "v1",
    cast: [
      {
        id: "roi",
        name: "roi",
        look: "l",
        image: null,
        image_kind: "generated",
        real_person: false,
      },
    ],
    scenes,
    missing: [],
    problems: [],
    target_duration: [35, 50],
    ...extra,
  }) as unknown as RunDetail;

let current: RunDetail;
/** The task of the run being followed, if any (« en cours » by default, with its events so far). */
let runningJob: Record<string, unknown> | null = null;
/** Every path asked to the fake server since the last `fake()`. */
let seen: string[] = [];
let calls: {
  path: string;
  method: string;
  body: Record<string, unknown> | null;
}[];

function fake() {
  calls = [];
  seen = [];
  globalThis.fetch = vi.fn(
    async (url: RequestInfo | URL, init?: RequestInit) => {
      const target = new URL(String(url), "http://localhost");
      const path = target.pathname;
      const method = init?.method ?? "GET";
      seen.push(path);
      const body =
        init?.body && typeof init.body === "string"
          ? (JSON.parse(init.body) as Record<string, unknown>)
          : null;
      if (path.startsWith("/api/jobs") && method === "GET") {
        if (path === "/api/jobs/j1")
          return new Response(
            JSON.stringify(
              runningJob ?? { id: "j1", label: "Tâche", status: "running", started_at: null, command: [], events: [] },
            ),
          );
        return new Response(JSON.stringify(runningJob ? [runningJob] : []));
      }
      if (path.endsWith("/publish"))
        return new Response(
          JSON.stringify({
            run: "r1",
            ready: true,
            blocker: null,
            video: { path: "final.mp4", version: "v1" },
            title: "T",
            platforms: [],
            cover: { scene: null, default_scene: null, candidates: [], exported: null },
          }),
        );
      if (path.endsWith("/stats"))
        return new Response(JSON.stringify({ measured: [], platforms: [] }));
      if (path === "/api/clips/models")
        return new Response(JSON.stringify(models));
      if (path === "/api/costs")
        return new Response(JSON.stringify({ month_usd: 0 }));
      if (path.endsWith("/plan"))
        return new Response(
          JSON.stringify({
            usd_low: 0,
            usd_high: 0,
            items: [],
            notes: [],
            warnings: [],
            paid: false,
          }),
        );
      if (path.endsWith("/layers/summary"))
        return new Response(
          JSON.stringify({
            scenes_2d: [],
            scenes_to_draw: [],
            drawings: 0,
            usd_low: 0,
            usd_high: 0,
            notes: [],
          }),
        );
      if (path.endsWith("/assembly") && method === "PUT") onAssemblySaved?.();
      if (path.endsWith("/assembly"))
        return new Response(
          JSON.stringify({ music: null, music_default: "none" }),
        );
      if (path.endsWith("/events")) return new Response("");
      if (method !== "GET") {
        calls.push({ path, method, body });
        // Every paid action asks for its confirmation first (409 + plan) until the request says « confirmed ».
        if (
          !body?.confirmed &&
          (path.endsWith("/jobs") || path.includes("/stages/")) &&
          !path.endsWith("/validate")
        ) {
          return new Response(
            JSON.stringify({
              detail: "Action payante",
              plan: {
                action: "x",
                items: [],
                usd_low: 0.1,
                usd_high: 0.1,
                notes: [],
                warnings: [],
                paid: true,
              },
            }),
            { status: 409 },
          );
        }
        if (path.endsWith("/clips/selection"))
          return new Response(
            JSON.stringify({
              usd_low: 0,
              usd_high: 0,
              items: [],
              notes: [],
              paid: false,
            }),
          );
        return new Response(
          JSON.stringify({
            id: "j1",
            status: "running",
            label: "x",
            command: [],
            run: "r1",
            events: [],
            stages: current.stages,
            job: null,
          }),
        );
      }
      if (path === "/api/runs/r1") return new Response(JSON.stringify(current));
      return new Response("{}");
    },
  ) as unknown as typeof fetch;
  window.HTMLMediaElement.prototype.play = vi.fn(async () => undefined);
}

const show = (stage?: string) =>
  render(
    <ConfirmProvider>
      <RunPage id="r1" stage={stage} />
    </ConfirmProvider>,
  );

const bar = async () =>
  within(await screen.findByRole("region", { name: "Actions de l'étape" }));

let onAssemblySaved: (() => void) | null = null;

afterEach(cleanup);
beforeEach(() => {
  runningJob = null;
  onAssemblySaved = null;
  window.localStorage.clear();
  window.location.hash = "";
});

const boardScenes = () => [
  scene(0, "missing"),
  scene(1, "pending"),
  scene(2, "done"),
];

describe("une seule action principale par étape et par état", () => {
  const cases: [string, StageState["status"], string | null][] = [
    ["script", "to_validate", "Valider"],
    ["script", "stale", "Relancer"],
    ["script", "failed", "Relancer"],
    ["factcheck", "to_validate", "Valider"],
    ["factcheck", "ready", "Lancer"],
    ["hook", "ready", "Chercher des accroches"],
    ["hook", "to_validate", "Valider l'accroche"],
    ["voice", "to_validate", "Valider"],
    ["voice", "stale", "Relancer"],
    ["cast", "to_validate", "Valider"],
    ["cast", "stale", "Relancer"],
    ["assemble", "ready", "Assembler la vidéo · gratuit"],
    ["assemble", "to_validate", "Valider et passer à la publication"],
    ["assemble", "stale", "Réassembler · gratuit"],
    ["assemble", "failed", "Réassembler · gratuit"],
    ["publish", "to_validate", "Terminer"],
  ];
  it.each(cases)("%s (%s)", async (name, status, label) => {
    current = make(stagesAt(name, status), boardScenes());
    fake();
    show(name);
    const region = await bar();
    const primaries = region
      .queryAllByRole("button")
      .filter((b) => b.className.includes("primary"));
    if (label === null) {
      expect(primaries).toHaveLength(0);
    } else {
      expect(primaries).toHaveLength(1);
      expect(primaries[0].textContent).toContain(label);
    }
    // No other main button anywhere on the page.
    expect(
      screen
        .getAllByRole("button")
        .filter(
          (b) => b.className.includes("primary") && !b.closest(".action-bar"),
        ),
    ).toHaveLength(0);
  });

  it("scène : toutes les images là, « Assembler » est l'action principale et valider la scène reste facultatif (#481)", async () => {
    current = make(
      stagesAt("keyframes", "validated").map((s) => (s.stage === "assemble" ? { ...s, status: "ready" as const } : s)),
      boardScenes(),
    );
    fake();
    show("keyframes");
    const region = await bar();
    expect(region.getByRole("button", { name: "Assembler la vidéo · gratuit" }).className).toContain("primary");
    expect(region.getByRole("button", { name: /^Valider la scène \d+$/ }).className).not.toContain("primary");
    expect(region.getByText(/⌘ Entrée assemble/)).toBeTruthy();
  });

  it("une image manque : la barre la nomme et n'offre pas l'assemblage (#481)", async () => {
    current = make(stagesAt("keyframes", "ready"), boardScenes(), {
      readiness: { missing_images: [1], outdated_images: [], missing_clips: [], pending_clips: [] },
    } as Partial<RunDetail>);
    fake();
    show("keyframes");
    const region = await bar();
    expect(region.getByRole("button", { name: "Lancer" }).className).toContain("primary");
    expect(region.getByRole("button", { name: "Aller à la scène 2" })).toBeTruthy();
    expect(region.queryByRole("button", { name: /^Assembler/ })).toBeNull();
    expect(region.getByText("Image manquante : scène 2.")).toBeTruthy();
  });

  it("vérification avec une affirmation fausse : la validation dit pourquoi elle est bloquée et propose deux sorties", async () => {
    current = make(stagesAt("factcheck", "to_validate"), [], {
      factcheck: {
        checks: [],
        accepted_by_user: false,
        outdated: false,
        false_count: 1,
        doubtful_count: 0,
      } as unknown as RunDetail["factcheck"],
    });
    fake();
    show("factcheck");
    const region = await bar();
    expect(
      (
        region.getByRole("button", {
          name: "Valider",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    expect(region.getByText(/jugée fausse/)).toBeTruthy();
    expect(
      region.getByRole("button", { name: "Maintenir le texte" }),
    ).toBeTruthy();
    expect(
      region.getByRole("button", { name: "Corriger le script" }),
    ).toBeTruthy();
  });
});

describe("« Autres actions » et « Ancienne vue » n'existent plus", () => {
  it("ni le menu, ni le bouton, ni le retour au tableau", async () => {
    current = make(stagesAt("keyframes", "to_validate"), boardScenes());
    fake();
    show("keyframes");
    await screen.findByRole("region", { name: "Tableau de scènes" });
    expect(screen.queryByText("Autres actions")).toBeNull();
    expect(screen.queryByText("Ancienne vue")).toBeNull();
    expect(screen.queryByText("Revenir au tableau de scènes")).toBeNull();
    expect(screen.queryByRole("button", { name: "Reprendre" })).toBeNull();
  });

  it("une vidéo trop ancienne pour le tableau reste lisible et dit qu'elle n'est plus modifiable ici", async () => {
    // Scenes without their states: only a very old run.
    const stages = stagesAt("keyframes", "to_validate");
    current = make(stages, [
      {
        index: 0,
        text: "Texte",
        clip: { status: "missing" },
      } as unknown as SceneView,
    ]);
    fake();
    show("keyframes");
    expect(
      await screen.findByText(/trop ancienne pour le tableau de scènes/),
    ).toBeTruthy();
    expect(
      screen.queryByRole("region", { name: "Tableau de scènes" }),
    ).toBeNull();
    expect((await bar()).getByText("Cette vidéo ne peut plus être modifiée ici.")).toBeTruthy();
  });
});

describe("chaque situation de l'ancien « Reprendre » garde une issue visible", () => {
  const redo: [string, string, string, string][] = [
    ["texte modifié", "script", "stale", "Relancer"],
    ["look modifié", "cast", "stale", "Relancer"],
    ["image déposée à la main", "keyframes", "stale", "Relancer"],
    ["sous-titres à refaire", "assemble", "stale", "Réassembler · gratuit"],
    ["étape échouée", "voice", "failed", "Relancer"],
  ];
  it.each(redo)(
    "%s : %s est %s, le bouton « %s » le relance",
    async (_situation, name, status, label) => {
      current = make(
        stagesAt(name, status as StageState["status"]),
        boardScenes(),
      );
      fake();
      show(name);
      const region = await bar();
      const button = region.getByRole("button", {
        name: label,
      }) as HTMLButtonElement;
      expect(button.disabled).toBe(false);
      await userEvent.click(button);
      await waitFor(() =>
        expect(calls.some((c) => c.path.endsWith(`/stages/${name}/run`))).toBe(
          true,
        ),
      );
    },
  );

  it("clip en attente chez le fournisseur : le tableau propose de le reprendre, sans payer deux fois", async () => {
    current = make(stagesAt("clips", "to_validate"), boardScenes());
    fake();
    show("clips");
    const resume = await screen.findByRole("button", {
      name: /Reprendre les clips en attente \(1\)/,
    });
    await userEvent.click(resume);
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.path.endsWith("/jobs") &&
            c.body?.action === "animate" &&
            c.body?.model === "magi-2",
        ),
      ).toBe(true),
    );
  });

  it("la voix peut être refaite après validation, avec sa mise en garde et son prix", async () => {
    current = make(stagesAt("voice", "to_validate"), []);
    fake();
    show("voice");
    await userEvent.click(
      await screen.findByRole("button", { name: "Refaire la voix" }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain(
      "c'est toute la voix qui sera refaite",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /Confirmer|Continuer|Oui|Lancer/ }),
    );
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.body?.action === "regenerate" &&
            c.body?.step === "voice" &&
            c.body?.confirmed === true,
        ),
      ).toBe(true),
    );
  });
});

describe("le tableau reprend ce que faisait l'ancienne vue", () => {
  it("modèle par défaut, Toutes / Aucune / Seulement les scènes sans clip", async () => {
    current = make(stagesAt("keyframes", "to_validate"), boardScenes());
    fake();
    show("keyframes");
    const select = (await screen.findByLabelText(
      /Modèle d'animation par défaut/,
    )) as HTMLSelectElement;
    expect(select.value).toBe("magi-2");
    await userEvent.selectOptions(select, "wan-3.0");
    await waitFor(() => {
      const put = calls.find((c) => c.path === "/api/clips/default-model");
      expect(put?.body).toEqual({ model: "wan-3.0" });
    });

    const selection = () =>
      calls.filter((c) => c.path.endsWith("/clips/selection")).at(-1)?.body;
    const choice = within(screen.getByRole("group", { name: "Clips IA :" }));
    await userEvent.click(choice.getByRole("button", { name: "Aucune" }));
    // The scene whose clip runs at the provider (1) stays selected.
    await waitFor(() => expect(selection()).toEqual({ scenes: [1] }));
    await userEvent.click(
      choice.getByRole("button", { name: "Seulement les scènes sans clip" }),
    );
    await waitFor(() => expect(selection()).toEqual({ scenes: [0, 1] }));
    await userEvent.click(choice.getByRole("button", { name: "Toutes" }));
    await waitFor(() => expect(selection()).toEqual({ scenes: null }));
    // None of these starts a paid task.
    expect(calls.some((c) => c.path.endsWith("/jobs"))).toBe(false);
  });
});

describe("alertes de la page (#228)", () => {
  const withQuality = (quality: Record<string, unknown>[], at = "voice", status: StageState["status"] = "to_validate") =>
    make(stagesAt(at, status), boardScenes(), { quality } as Partial<RunDetail>);

  it("une étape sans problème n'affiche plus aucun bloc « Qualité », ni bouton d'alertes", async () => {
    current = withQuality([]);
    fake();
    show("voice");
    await screen.findByRole("region", { name: "Actions de l'étape" });
    expect(screen.queryByText("Qualité")).toBeNull();
    expect(screen.queryByText(/Aucun avertissement/)).toBeNull();
    expect(screen.queryByRole("button", { name: /à regarder/ })).toBeNull();
  });

  it("depuis n'importe quelle étape, le bouton du haut compte les points, et un clic ouvre la bonne étape et la bonne scène", async () => {
    current = withQuality(
      [
        { stage: "keyframes", rule: "R1", message: "l'ouverture est lente", scene: 1, level: "watch", url: "https://example.org/r" },
        { stage: "script", rule: "R3", message: "la chute s'étire", level: "watch", url: "https://example.org/r" },
      ],
      "keyframes",
    );
    fake();
    show("script");
    // Not in the stage any more: the alerts are in the header only.
    expect(screen.queryByText(/l'ouverture est lente/)).toBeNull();
    await userEvent.click(await screen.findByRole("button", { name: /2 à regarder/ }));
    await userEvent.click(screen.getAllByRole("button", { name: "Voir" })[0]);
    // The board of scenes is shown, with the scene of the alert open (scene 2: index 1).
    expect(await screen.findByRole("region", { name: "Tableau de scènes" })).toBeTruthy();
    // The scene of the alert is the one shown (scene 2), and the address names it.
    expect((await screen.findByRole("button", { name: /^Scène 2 :/ })).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("button", { name: /^Scène 1 :/ }).getAttribute("aria-current")).toBeNull();
    await waitFor(() => expect(window.location.hash).toContain("/scenes/2"));
  });

  it("une affirmation fausse reste écrite dans la page, sans ouvrir la liste, avec un accès à l'étape", async () => {
    current = withQuality(
      [{ stage: "factcheck", rule: "", message: "1 affirmation jugée fausse.", level: "blocking", url: "" }],
      "factcheck",
    );
    fake();
    show("script");
    expect(await screen.findByText("1 affirmation jugée fausse.")).toBeTruthy();
    expect(screen.getByText("À corriger ·")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Ouvrir l'étape" }));
    await waitFor(() => expect(window.location.hash).toContain("/factcheck"));
  });

  it("le même message n'apparaît pas deux fois dans la page", async () => {
    current = withQuality(
      [
        { stage: "factcheck", rule: "", message: "1 affirmation jugée fausse.", level: "blocking", url: "" },
        { stage: "voice", rule: "R7", message: "trop vite à lire", scene: 0, level: "watch", url: "https://example.org/r" },
      ],
      "voice",
    );
    fake();
    show("voice");
    await screen.findByText("1 affirmation jugée fausse.");
    expect(screen.getAllByText("1 affirmation jugée fausse.")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: /1 à regarder · 1 à corriger/ }));
    expect(screen.getAllByText("1 affirmation jugée fausse.")).toHaveLength(1); // the list holds the other kind only
    expect(screen.getAllByText(/trop vite à lire/)).toHaveLength(1);
  });

  it("aucun avertissement ne désactive une validation", async () => {
    current = withQuality(
      [{ stage: "voice", rule: "R7", message: "trop vite à lire", scene: 0, level: "watch", url: "https://example.org/r" }],
      "voice",
    );
    fake();
    show("voice");
    const region = await bar();
    expect((region.getByRole("button", { name: "Valider" }) as HTMLButtonElement).disabled).toBe(false);
  });
});


describe("chargement à l'endroit où le résultat arrive (#229)", () => {
  const job = (events: unknown[]) => ({
    id: "j1", label: "Écrire le script", status: "running", started_at: new Date(Date.now() - 20_000).toISOString(),
    command: [], run: "r1", events,
  });

  it("script : les phases, des lignes grises, la zone occupée, et la consigne de rester dans l'application", async () => {
    current = make(stagesAt("script", "running"), []);
    runningJob = job([
      { type: "step", step: "script", status: "started" },
      { type: "progress", step: "script", detail: "Relecture", phase: "review" },
    ]);
    fake();
    show("script");
    expect(await screen.findByText(/Relecture comme un spectateur \(en cours\)/)).toBeTruthy();
    expect(screen.getByText(/Écriture \(fait\)/)).toBeTruthy();
    expect(screen.getByText(/Vous pouvez quitter cette page, l'écriture continue/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Script" }).closest("section")?.getAttribute("aria-busy")).toBe("true");
  });

  it("vérification : phases de recherche puis de verdicts, même sans rapport encore", async () => {
    current = make(stagesAt("factcheck", "running"), []);
    runningJob = job([
      { type: "step", step: "factcheck", status: "started" },
      { type: "progress", step: "factcheck", detail: "Recherche des sources sur le web", phase: "search" },
    ]);
    fake();
    show("factcheck");
    expect(await screen.findByText(/Recherche des sources \(en cours\)/)).toBeTruthy();
    expect(screen.getByText(/Verdicts/)).toBeTruthy();
  });

  it("voix : l'onde et le temps écoulé (jamais un pourcentage)", async () => {
    current = make(stagesAt("voice", "running"), []);
    runningJob = job([{ type: "step", step: "voice", status: "started" }]);
    fake();
    const { container } = show("voice");
    expect(await screen.findByText(/Voix en cours de lecture/)).toBeTruthy();
    expect(container.querySelector(".wave-loading")).not.toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("redessiner un personnage : l'ancienne image reste visible, atténuée, jusqu'à l'arrivée de la nouvelle", async () => {
    current = make(stagesAt("cast", "running"), [], {
      cast: [{ id: "roi", name: "le roi", look: "l", image: { path: "visuals/cast/roi.png", version: "a" }, image_kind: "generated", real_person: false }],
    } as Partial<RunDetail>);
    runningJob = job([
      { type: "step", step: "visuals", status: "started" },
      { type: "scene", step: "visuals", scene: "roi", status: "started", cast: true },
    ]);
    fake();
    show("cast");
    const old = await screen.findByAltText("le roi (en cours de redessin)");
    expect(old.className).toContain("dimmed");
    expect(screen.getByText("Redessin en cours…")).toBeTruthy();
  });

  it("un personnage pas encore dessiné montre le cadre qui se remplit, pas une zone vide", async () => {
    current = make(stagesAt("cast", "running"), [], {
      cast: [{ id: "roi", name: "le roi", look: "l", image: null, image_kind: "missing", real_person: false }],
    } as Partial<RunDetail>);
    runningJob = job([
      { type: "step", step: "visuals", status: "started" },
      { type: "scene", step: "visuals", scene: "roi", status: "started", cast: true },
    ]);
    fake();
    const { container } = show("cast");
    await waitFor(() => expect(container.querySelector(".image-loading")).not.toBeNull());
    expect(screen.queryByText("Pas encore dessiné")).toBeNull();
  });

  it("tableau de scènes : l'image de la scène dessinée garde l'ancienne image atténuée", async () => {
    current = make(stagesAt("keyframes", "running"), [scene(0, "missing", { image: { path: "visuals/scene_00.png", version: "a" } } as Partial<SceneView>)]);
    runningJob = job([
      { type: "step", step: "visuals", status: "started" },
      { type: "scene", step: "visuals", scene: 0, status: "started" },
    ]);
    fake();
    show("keyframes");
    const old = await screen.findByAltText("Image clé de la scène 1 (en cours de dessin)");
    expect(old.className).toContain("dimmed");
  });

  it("la place du bandeau est réservée : le contenu ne bouge pas quand une tâche commence ou finit", async () => {
    current = make(stagesAt("script", "to_validate"), []);
    fake();
    const { container } = show("script");
    await screen.findByRole("region", { name: "Actions de l'étape" });
    expect(container.querySelector(".job-slot")).not.toBeNull(); // present with no task at all
  });
});


describe("Assemblage et Publication sont deux pages distinctes (#230)", () => {
  const final = { path: "final.mp4", version: "v1" };

  it("l'assemblage n'a ni kit de publication, ni résultats, ni liste de validation, ni estimation de clips", async () => {
    current = make(stagesAt("assemble", "to_validate"), boardScenes(), { final } as Partial<RunDetail>);
    fake();
    show("assemble");
    await screen.findByRole("heading", { name: "Réglages du montage" });
    expect(screen.getByRole("heading", { name: "Vidéo assemblée" })).toBeTruthy();
    for (const name of [/Liste de validation/, /Publier/, /Copier/, /Couverture/, /Animation des/]) {
      expect(screen.queryByText(name)).toBeNull();
    }
    expect(screen.queryByRole("heading", { name: "Publier à la main" })).toBeNull();
  });

  it("la publication montre la vidéo, pas les réglages du montage", async () => {
    current = make(stagesAt("publish", "to_validate"), boardScenes(), { final } as Partial<RunDetail>);
    fake();
    show("publish");
    await screen.findByRole("heading", { name: "Publier à la main" });
    expect(screen.queryByRole("heading", { name: "Réglages du montage" })).toBeNull();
    // The results are in their own page: the video page reads no statistics at all (#232).
    expect(seen.some((u) => u.includes("/stats"))).toBe(false);
    expect(screen.queryByLabelText("Effets du montage")).toBeNull();
  });

  it("avant le premier assemblage : les réglages et « Assembler la vidéo · gratuit », pas de lecteur vide", async () => {
    current = make(stagesAt("assemble", "ready"), boardScenes());
    fake();
    const { container } = show("assemble");
    await screen.findByRole("heading", { name: "Réglages du montage" });
    expect(container.querySelector("video")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Vidéo assemblée" })).toBeNull();
    expect(await screen.findByRole("button", { name: "Assembler la vidéo · gratuit" })).toBeTruthy();
  });

  it("un réglage changé après l'assemblage : « Réassembler » devient l'action principale et une ligne le dit", async () => {
    current = make(stagesAt("assemble", "to_validate"), boardScenes(), {
      final,
      assembly_outdated: true,
      outdated_reason: "Un réglage a changé depuis l'assemblage : réassemblez la vidéo pour qu'il compte.",
    } as Partial<RunDetail>);
    fake();
    show("assemble");
    expect(await screen.findAllByText(/Un réglage a changé depuis l'assemblage/)).not.toHaveLength(0);
    const region = await bar();
    expect(region.getByRole("button", { name: "Réassembler · gratuit" }).className).toContain("primary");
    expect(region.queryByRole("button", { name: /Valider et passer à la publication/ })).toBeNull();
    expect(region.getByRole("button", { name: "Valider tel quel" }).className).not.toContain("primary");
  });

  it("une image changée : la raison du serveur, avec sa scène, et « Réassembler » en principal (#504)", async () => {
    const reason = "L'image de la scène 4 a changé depuis l'assemblage : réassemblez pour la voir dans la vidéo.";
    current = make(stagesAt("assemble", "to_validate"), boardScenes(), {
      final,
      assembly_outdated: true,
      outdated_scenes: [3],
      outdated_reason: reason,
    } as Partial<RunDetail>);
    fake();
    show("assemble");
    expect((await screen.findAllByText(new RegExp("L'image de la scène 4 a changé"))).length).toBeGreaterThan(1);
    expect((await bar()).getByRole("button", { name: "Réassembler · gratuit" }).className).toContain("primary");
  });

  it("à jour : « Valider la vidéo et passer à la publication » reste l'action principale, sans ligne d'alerte", async () => {
    current = make(stagesAt("assemble", "to_validate"), boardScenes(), { final, assembly_outdated: false } as Partial<RunDetail>);
    fake();
    show("assemble");
    const region = await bar();
    expect(region.getByRole("button", { name: "Valider et passer à la publication" }).className).toContain("primary");
    expect(screen.queryByText(/Un réglage a changé/)).toBeNull();
  });

  it("une rangée de vignettes ouvre la scène dans l'étape Scènes", async () => {
    current = make(stagesAt("assemble", "to_validate"), boardScenes(), { final } as Partial<RunDetail>);
    fake();
    show("assemble");
    await userEvent.click(await screen.findByRole("button", { name: "Ouvrir la scène 2" }));
    await waitFor(() => expect(window.location.hash).toContain("/scenes/2"));
  });
});

describe("les étapes restent les mêmes (#372)", () => {
  const reopened = () =>
    stagesAt("keyframes", "locked").map((s) => (s.stage === "cast" ? { ...s, status: "to_validate" as const } : s));

  it("personnages rouverts avec des scènes faites : le tableau reste, avec le rappel", async () => {
    current = make(reopened(), boardScenes());
    fake();
    show("keyframes");
    await screen.findByRole("region", { name: "Tableau de scènes" });
    expect(screen.getByText(/Personnages à valider/)).toBeTruthy();
    expect(screen.queryByText(/trop ancienne/)).toBeNull();
    expect(screen.queryByText(/Images clés/)).toBeNull();
  });

  it("rien de dessiné : « Scènes » dit quelle étape valider d'abord", async () => {
    const untouched = boardScenes().map((s) => ({
      ...s,
      states: { image: { status: "locked" }, animation: { status: "locked" }, montage: { status: "locked" } },
    })) as unknown as SceneView[];
    current = make(reopened(), untouched);
    fake();
    show("keyframes");
    expect((await screen.findAllByText(/Validez d'abord « /)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("region", { name: "Tableau de scènes" })).toBeNull();
    expect(screen.queryByText(/trop ancienne/)).toBeNull();
  });
});

describe("la barre n'est jamais vide et « Réassembler » reste possible (#480)", () => {
  const final = { path: "final.mp4", version: "v1" };
  const statuses: StageState["status"][] = ["locked", "ready", "running", "failed", "to_validate", "validated", "stale"];
  const names = ["script", "factcheck", "hook", "voice", "mood", "cast", "keyframes", "clips", "assemble", "publish"];

  it.each(names.flatMap((name) => statuses.map((status) => [name, status] as const)))(
    "%s %s : un bouton ou une phrase",
    async (name, status) => {
      current = make(stagesAt(name, status), boardScenes(), { final } as Partial<RunDetail>);
      fake();
      show(name);
      const region = await screen.findByRole("region", { name: "Actions de l'étape" });
      expect(region.textContent?.trim()).toBeTruthy();
    },
  );

  it("montage validé : « Passer à la publication » en principal, « Réassembler » à côté, même après publication", async () => {
    current = make(stagesAt("assemble", "validated"), boardScenes(), {
      final,
      published: [{}],
    } as unknown as Partial<RunDetail>);
    fake();
    show("assemble");
    const region = await bar();
    expect(region.getByRole("button", { name: "Passer à la publication" }).className).toContain("primary");
    expect(region.getByRole("button", { name: "Réassembler · gratuit" }).className).not.toContain("primary");
    expect(region.getByText("La vidéo déjà publiée ne change pas.")).toBeTruthy();
  });

  it("un choix de montage enregistré fait apparaître « Réassembler » en principal sans recharger la page", async () => {
    current = make(stagesAt("assemble", "validated"), boardScenes(), { final } as Partial<RunDetail>);
    fake();
    onAssemblySaved = () => {
      current = make(stagesAt("assemble", "to_validate"), boardScenes(), {
        final,
        assembly_outdated: true,
      } as Partial<RunDetail>);
    };
    show("assemble");
    fireEvent.click(await screen.findByRole("radio", { name: "Normales" }));
    await waitFor(async () =>
      expect((await bar()).getByRole("button", { name: "Réassembler · gratuit" }).className).toContain("primary"),
    );
  });

  it("une vidéo de l'ancien montage le dit sur le bouton qui la réassemble (#517)", async () => {
    current = make(stagesAt("assemble", "validated"), boardScenes(), { final, old_montage: true } as Partial<RunDetail>);
    fake();
    show("assemble");
    await waitFor(async () =>
      expect((await bar()).getByRole("button", { name: "Réassembler (nouveau montage) · gratuit" })).toBeTruthy(),
    );
  });

  it("les images et clips pas à jour sont dits avant d'assembler, avec un lien par scène (#481)", async () => {
    current = make(stagesAt("assemble", "ready"), boardScenes(), {
      readiness: { missing_images: [], outdated_images: [3, 8], missing_clips: [1], pending_clips: [] },
    } as Partial<RunDetail>);
    fake();
    show("assemble");
    expect(await screen.findByRole("button", { name: "Ouvrir la scène 4" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Ouvrir la scène 9" })).toBeTruthy();
    expect(screen.getByText(/elle sera montée telle quelle/)).toBeTruthy();
    expect((await bar()).getByRole("button", { name: "Assembler la vidéo · gratuit" })).toBeTruthy();
  });
});
