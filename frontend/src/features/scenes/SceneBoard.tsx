import { ModelsOffer } from "../../shared/ParallaxModels";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  json,
  mediaUrl,
  type ClipModelView,
  type AmbienceView,
  type CostsReport,
  type JobView,
  type LayersSummary,
  type Plan,
  type RunDetail,
  type SceneView,
  type StageState,
} from "../../api/client";
import { STEP_LABELS, formatUsd } from "../../format";
import { CAMERA_LABELS } from "../../labels";
import { AmbienceBlock } from "./AmbienceBlock";
import { ArchivePanel } from "./ArchivePanel";
import { useConfirm, useConfirmText, withConfirmation } from "../../shared/Confirm";
import { ImageDrop } from "../../shared/Editors";
import { ImageVersions } from "../../shared/ImageVersions";
import { ImageLoading } from "../../shared/Loading";
import { PreviewPlayer } from "../../shared/PreviewPlayer";
import { ImagePlan, MotionPlan } from "./ScenePlan";
import { typed as drafts, useDraft } from "../../shared/drafts";
import { Engine2DPanel } from "./Engine2DPanel";
import { TextArea } from "../../ui/TextArea";
import { Badge } from "../../ui/Badge";
import { Panel } from "../../ui/Panel";
import { Button, LinkButton } from "../../ui/Button";
import { Checkbox, NumberInput, Select, TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";

export const PARTS = ["image", "animation", "montage"] as const;
type Part = (typeof PARTS)[number];

const PART_LABELS: Record<Part, string> = { image: "Image", animation: "Animation", montage: "Montage" };

/** Status of a part of a scene, in words (never by colour alone). */
export const PART_STATUS_TEXT: Record<string, string> = {
  locked: "verrouillée",
  ready: "à faire",
  running: "en cours",
  failed: "en échec",
  to_validate: "à valider",
  validated: "validée",
  stale: "à revalider",
  skipped: "non animée",
};

const MOVES: [string, string][] = [
  ["auto", "Automatique"],
  ["in", "Avancée"],
  ["out", "Recul"],
  ["left", "Vers la gauche"],
  ["right", "Vers la droite"],
  ["none", "Aucun mouvement"],
];

const DEPTHS: Record<string, string> = { soft: "Douce", strong: "Forte", flat: "À plat" };

interface Assembly {
  flash_scenes: number[];
  transition_scenes?: number[];
  transition_suggestions?: number[];
  camera_moves: Record<string, string> | null;
  camera_effective: string[];
  depth_choices?: Record<string, string> | null;
  depth_default?: string;
  depth_available?: boolean;
  warnings: string[];
}

const partState = (scene: SceneView, part: Part) => scene.states?.[part];
const isDone = (scene: SceneView) =>
  PARTS.every((part) => ["validated", "skipped"].includes(partState(scene, part)?.status ?? ""));

const hasStates = (scene: SceneView) => PARTS.every((part) => partState(scene, part));

/** The board can be drawn for a run whose scenes carry their states (older runs only say why it is not there). */
export function hasBoard(detail: RunDetail): boolean {
  const scenes = detail.scenes ?? [];
  return scenes.length > 0 && scenes.every(hasStates);
}

/** True once something of a scene exists: the board then stays readable even if the characters are reopened (#372). */
export const anySceneMade = (scenes: SceneView[]) =>
  scenes.some((s) =>
    PARTS.some((part) => ["to_validate", "validated", "stale", "failed", "running"].includes(partState(s, part)?.status ?? "")),
  );

/**
 * The stages of the stepper, the same from the first day of a video to its publication (#372): the engine's two
 * image stages are always one « Scènes » step (« 5 / 9 scènes validées »). The engine decides every status.
 */
export function boardStages(stages: StageState[], scenes: SceneView[]): StageState[] {
  const keyframes = stages.find((s) => s.stage === "keyframes");
  const clips = stages.find((s) => s.stage === "clips");
  const states = scenes.flatMap((s) => PARTS.map((part) => partState(s, part)?.status ?? "locked"));
  const done = scenes.filter(isDone).length;
  let status: StageState["status"] = "ready";
  if (states.includes("failed")) status = "failed";
  else if (states.includes("running")) status = "running";
  else if (states.includes("stale")) status = "stale";
  else if (scenes.length > 0 && done === scenes.length) status = "validated";
  else if (states.includes("to_validate")) status = "to_validate";
  else if (keyframes?.status === "locked" || scenes.length === 0) status = "locked";
  // Scenes without states (an old run): the engine's two stages say where it stands.
  const known = scenes.every(hasStates);
  if (!known) status = [keyframes, clips].find((s) => s && s.status !== "validated" && s.status !== "skipped")?.status ?? "validated";
  // A forced stage is validated whatever its scenes say (#352): the engine decided, the board repeats it.
  const global = [keyframes, clips].filter((s): s is StageState => !!s);
  const forced =
    status !== "running" &&
    global.some((s) => s.forced) &&
    global.every((s) => s.status === "validated" || s.status === "skipped");
  if (forced) status = "validated";
  const board = {
    ...(keyframes ?? clips),
    forced,
    stage: "scenes",
    label: "Scènes",
    status,
    detail: known && scenes.length > 0 ? `${done} / ${scenes.length} scènes validées` : "",
    stale_reason: forced ? null : (clips?.stale_reason ?? keyframes?.stale_reason ?? null),
  } as StageState;
  const out: StageState[] = [];
  for (const stage of stages) {
    if (stage.stage === "keyframes") out.push(board);
    else if (stage.stage === "clips") continue;
    else if (stage.stage === "assemble") out.push({ ...stage, label: "Assemblage" });
    else out.push(stage);
  }
  return out;
}

interface BoardProps {
  /** The animation Claude proposed for a scene: put in its draft, saved only by the user. */
  proposal?: { scene: number; motion: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  detail: RunDetail;
  busy: boolean;
  models: ClipModelView[];
  /** A task was started (the page follows it). */
  onJob: (job: JobView) => void;
  reload: () => void;
  onError: (message: string | null) => void;
  /** The catalogue is read again (after the default model changed). */
  onModels: () => void;
  /** Scenes whose key frame is being drawn right now (from the task's events): their image area shows it (#229). */
  drawing?: number[];
  /** True while a drawing task runs: scenes without an image that are not being drawn yet are waiting (#233). */
  drawingActive?: boolean;
  /** Status of each drawing of the running task, by drawing id, and what it is doing in words (#272). */
  layerStatus?: Record<string, string>;
  taskText?: string | null;
  /** The scene shown (0-based), or null for the first one to validate; the page keeps it in the address. */
  selected?: number | null;
  onSelect?: (index: number) => void;
  /** Validates a whole scene in one gesture (⌘ Entrée); the bar's button does the same. */
  onValidate?: (index: number) => void;
  /** The contact sheet (all the images at once) is shown instead of one scene (#235); the page keeps it for the bar. */
  sheet?: boolean;
  onSheet?: (on: boolean) => void;
}

/** Worst state of the parts of a scene, for its thumbnail (the engine decides each part; this only picks one). */
const STATUS_ORDER = ["failed", "running", "stale", "to_validate", "ready", "locked", "validated"];
function sceneStatus(scene: SceneView): string {
  const statuses = PARTS.map((part): string => partState(scene, part)?.status ?? "locked").filter(
    (status) => status !== "skipped",
  );
  return STATUS_ORDER.find((status) => statuses.includes(status)) ?? "validated";
}
/** A mark that goes with the words, so that the state is never given by colour alone. */
const STATUS_SYMBOL: Record<string, string> = {
  failed: "!",
  running: "…",
  stale: "↻",
  to_validate: "●",
  ready: "○",
  locked: "–",
  validated: "✓",
};

/** The price of an action read from the plan route (free); null while unknown or when nothing is paid. */
function usePrice(path: string, version: string | undefined): number | null {
  const [price, setPrice] = useState<{ path: string; usd: number } | null>(null);
  useEffect(() => {
    api<Plan>(path).then(
      (plan) => setPrice({ path, usd: plan.usd_high }),
      () => setPrice(null),
    );
  }, [path, version]);
  return price && price.path === path && price.usd > 0 ? price.usd : null;
}

const PART_TONES: Record<string, "ok" | "attention" | "error"> = { validated: "ok", stale: "attention", failed: "error" };

/**
 * The scenes, one at a time (#233): a strip of thumbnails with the state of each scene, then the scene chosen with its
 * image, its text and its three blocks (movement, image, montage). The engine decides every state; the strip and the
 * panel only show them.
 */
export function SceneBoard({
  detail,
  busy,
  models,
  onJob,
  reload,
  onError,
  onModels,
  drawing = [],
  drawingActive = false,
  layerStatus = {},
  taskText = null,
  selected = null,
  onSelect,
  onValidate,
  sheet = false,
  onSheet,
  proposal,
  onRewrite,
}: BoardProps) {
  const run = detail.id;
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const scenes = detail.scenes ?? [];
  const ask = useConfirm();
  const [assembly, setAssembly] = useState<Assembly | null>(null);
  const [month, setMonth] = useState<CostsReport | null>(null);
  const [layers, setLayers] = useState<LayersSummary | null>(null);
  const [ambience, setAmbience] = useState<AmbienceView | null>(null);

  const loadAssembly = useCallback(
    () =>
      api<Assembly>(`${base}/assembly`).then(
        (a) => setAssembly(a),
        () => setAssembly(null),
      ),
    [base],
  );
  useEffect(() => {
    void loadAssembly();
  }, [loadAssembly, detail.version]);
  useEffect(() => {
    api<LayersSummary>(`${base}/layers/summary`).then(
      (l) => setLayers(l),
      () => setLayers(null),
    );
  }, [base, detail.version]);
  useEffect(() => {
    api<AmbienceView>(`${base}/ambience`).then(
      (a) => setAmbience(a),
      () => setAmbience(null),
    );
  }, [base, detail.version]);
  useEffect(() => {
    api<CostsReport>("/api/costs").then(
      (c) => setMonth(c),
      () => setMonth(null),
    );
  }, [detail.version]);

  const waiting = scenes.filter((s) => !isDone(s));
  const known = selected !== null && scenes.some((s) => s.index === selected);
  // The next scene to validate: one with a part to validate, to revalidate or failed, else the first not done.
  const toValidate = waiting.filter((s) => ["to_validate", "stale", "failed"].includes(sceneStatus(s)));
  const nextWaiting = toValidate[0] ?? waiting[0];
  const shownIndex = known ? selected : (nextWaiting?.index ?? scenes[0]?.index ?? 0);
  // Opening on the first scene to validate pins it (and the address), so that validating it does not jump by itself.
  useEffect(() => {
    if (!known && scenes.length > 0) onSelect?.(shownIndex);
  }, [known, scenes.length, shownIndex, onSelect]);
  const choose = (index: number) => onSelect?.(index);

  const fail = (e: unknown) => onError((e as Error).message);
  const task = async (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => {
    onError(null);
    try {
      const job = await withConfirmation(ask, title, send, warning);
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  /** Saves which scenes are animated (null = every scene); a scene whose clip is running stays selected. */
  const selectScenes = async (list: number[] | null) => {
    onError(null);
    const running = scenes.filter((s) => s.clip?.status === "pending").map((s) => s.index);
    const body = list === null ? null : [...new Set([...list, ...running])].sort((a, b) => a - b);
    try {
      await api<Plan>(`${base}/clips/selection`, json("PUT", { scenes: body }));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const selectOne = async (index: number, checked: boolean) => {
    onError(null);
    const chosen = new Set(scenes.filter((s) => s.selected).map((s) => s.index));
    if (checked) chosen.add(index);
    else chosen.delete(index);
    try {
      await api(
        `${base}/clips/selection`,
        json("PUT", { scenes: chosen.size === scenes.length ? null : [...chosen].sort((a, b) => a - b) }),
      );
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const missingImages = scenes.filter((s) => !s.image).map((s) => s.index);
  const toAnimate = scenes.filter((s) => s.selected && s.clip?.status === "missing").map((s) => s.index);
  const toDraw = layers?.scenes_to_draw ?? [];
  const model = models.find((m) => m.default);
  const pending = scenes.filter((s) => s.clip?.status === "pending");
  const missingSounds = ambience?.missing ?? [];
  const alertsOf = (index: number) => (detail.quality ?? []).filter((a) => a.scene === index);
  const scene = scenes.find((s) => s.index === shownIndex);
  const position = scenes.findIndex((s) => s.index === shownIndex);
  const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

  // Keyboard (#234): ← → change the scene, Espace plays or pauses, ⌘ Entrée validates. Nothing is paid by a key,
  // and nothing happens while a field, a menu, a button (for Espace) or a dialog has the focus.
  const here = position >= 0 ? position : 0;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName ?? "";
      if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || target?.isContentEditable) return;
      if (document.querySelector('[role="dialog"], dialog[open]')) return;
      if (event.altKey || sheet) return;
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        if (scene && !event.repeat) onValidate?.(scene.index);
      } else if (event.metaKey || event.ctrlKey) {
        return;
      } else if (event.key === "ArrowLeft" && here > 0) {
        event.preventDefault();
        choose(scenes[here - 1].index);
      } else if (event.key === "ArrowRight" && here < scenes.length - 1) {
        event.preventDefault();
        choose(scenes[here + 1].index);
      } else if (event.key === " " && tag !== "BUTTON" && tag !== "A") {
        const video = document.querySelector<HTMLVideoElement>(".scene-media video");
        if (!video) return;
        event.preventDefault();
        if (video.paused) void video.play();
        else video.pause();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // The thumbnail of the scene shown stays visible when the strip scrolls (narrow window).
  const strip = useRef<HTMLOListElement>(null);
  useEffect(() => {
    strip.current?.querySelector('[aria-current="true"]')?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [shownIndex]);

  /** One scene as a button: image, number, written state, symbol and alert mark. Opens the scene. */
  const tile = (s: SceneView, large: boolean) => {
    const status = sceneStatus(s);
    const isDrawing = drawing.includes(s.index);
    const isWaiting = drawingActive && !isDrawing && !s.image;
    const alerts = alertsOf(s.index);
    const state = isDrawing
      ? "dessin en cours"
      : isWaiting
        ? "en attente de dessin"
        : (PART_STATUS_TEXT[status] ?? status);
    return (
      <Button
        className={`film film-${status}${large ? " film-large" : ""}${isWaiting ? " film-waiting" : ""}${s.index === shownIndex ? " film-current" : ""}`}
        aria-label={`Scène ${s.index + 1} : ${state}${alerts.length ? ", avec une alerte" : ""}`}
        aria-current={s.index === shownIndex ? "true" : undefined}
        onClick={() => {
          choose(s.index);
          if (large) onSheet?.(false);
        }}
      >
        <span className="film-image">
          {isDrawing ? (
            <ImageLoading label="Dessin en cours" />
          ) : s.image ? (
            <img key={s.image.version} className="fade-in" src={mediaUrl(run, s.image)} alt="" loading="lazy" />
          ) : (
            <span className="film-empty" />
          )}
        </span>
        <span className="film-num">
          {s.index + 1}{" "}
          <span aria-hidden="true">
            {isDrawing ? "…" : isWaiting ? "◌" : (STATUS_SYMBOL[status] ?? "")}
            {alerts.length ? " ⚠" : ""}
          </span>
        </span>
        <span className="film-state">{state}</span>
      </Button>
    );
  };

  // The contact sheet (#235): the same states as the strip, filtered by state or by character.
  // The rhythm preview (#236): the whole video, or the scene with its neighbours.
  const [play, setPlay] = useState<{ from?: number; to?: number } | null>(null);
  const voiceState = (detail.stages ?? []).find((st) => st.stage === "voice");
  const voiceStale = voiceState?.status === "stale" ? "La voix est à refaire : l'aperçu joue l'ancienne voix." : null;
  const [filter, setFilter] = useState("all");
  const [character, setCharacter] = useState("");
  const counts = (status: string) => scenes.filter((s) => sceneStatus(s) === status).length;
  const allChoices: [string, string, number][] = [
    ["all", "Toutes", scenes.length],
    ["to_validate", "À valider", counts("to_validate")],
    ["stale", "À revalider", counts("stale")],
    ["failed", "En échec", counts("failed")],
  ];
  // A filter with no scene is not offered.
  const filterChoices = allChoices.filter(([id, , n]) => id === "all" || n > 0);
  const activeFilter = filterChoices.some(([id]) => id === filter) ? filter : "all";
  const castChoices = (detail.cast ?? [])
    .map((c) => ({ id: c.id, name: c.name, n: scenes.filter((s) => s.shot?.characters?.includes(c.id)).length }))
    .filter((c) => c.n > 0);
  const reference = character ? (detail.cast ?? []).find((c) => c.id === character) : undefined;
  const shownScenes = scenes.filter(
    (s) =>
      (activeFilter === "all" || sceneStatus(s) === activeFilter) &&
      (!character || s.shot?.characters?.includes(character)),
  );

  return (
    <section className="scene-board" aria-label="Tableau de scènes">
      <div className="board-head">
        <p className="small">
          <strong>
            {scenes.filter(isDone).length} sur {scenes.length} validées
          </strong>
          {month ? (
            <>
              {" · "}Mois en cours : <strong>{formatUsd(month.month_usd)}</strong>
            </>
          ) : null}
        </p>
        {missingImages.length > 0 || toDraw.length > 0 || toAnimate.length > 0 || missingSounds.length > 0 ? (
          <div className="actions board-group-actions" role="group" aria-label="Actions groupées">
            {missingImages.length > 0 ? (
              <span className="small">
                {missingImages.length} {plural(missingImages.length, "image manquante", "images manquantes")} ·{" "}
                <Button
                  disabled={busy}
                  onClick={() =>
                    task("Dessiner les images manquantes", (confirmed) =>
                      api<JobView>(
                        `${base}/jobs`,
                        json("POST", { action: "regenerate", step: "visuals", scenes: missingImages, confirmed }),
                      ),
                    )
                  }
                >
                  Dessiner les images manquantes
                </Button>
              </span>
            ) : null}
            {missingSounds.length > 0 ? (
              <span className="small">
                <Button
                  disabled={busy}
                  onClick={() =>
                    task("Générer les bruitages manquants", (confirmed) =>
                      api<JobView>(`${base}/ambience/generate-missing`, json("POST", { confirmed })),
                    )
                  }
                >
                  Générer les bruitages manquants ({missingSounds.length}, ≈ {formatUsd(ambience?.missing_usd ?? 0)})
                </Button>
              </span>
            ) : null}
            {toDraw.length > 0 ? (
              <span className="small">
                {toDraw.length} {plural(toDraw.length, "scène sans calques", "scènes sans calques")}
                {layers && layers.usd_high > 0 ? ` · ≈ ${formatUsd(layers.usd_high)}` : ""} ·{" "}
                <Button
                  disabled={busy}
                  title="Dessine les calques manquants des scènes en moteur 2D, les compose, puis lance leur aperçu (une confirmation avant tout paiement)."
                  onClick={() =>
                    task("Lancer l'animation 2D des scènes", (confirmed) =>
                      api<JobView>(
                        `${base}/layers/draw`,
                        json("POST", { scenes: null, then_preview: true, confirmed }),
                      ),
                    )
                  }
                >
                  Lancer l'animation 2D des {toDraw.length} {plural(toDraw.length, "scène", "scènes")}
                </Button>
              </span>
            ) : null}
            {toAnimate.length > 0 ? (
              <span className="small">
                {toAnimate.length} {plural(toAnimate.length, "scène à animer", "scènes à animer")}
                {model && !model.key_set ? " · clé du modèle manquante" : ""} ·{" "}
                <Button
                  disabled={busy || !model?.key_set}
                  onClick={() =>
                    task("Générer les clips IA des scènes cochées", (confirmed) =>
                      api<JobView>(`${base}/jobs`, json("POST", { action: "animate", model: model?.id, confirmed })),
                    )
                  }
                >
                  Générer les clips IA ({toAnimate.length})
                </Button>
              </span>
            ) : null}
          </div>
        ) : null}
        <div className="actions">
          <label className="small">
            Modèle d'animation par défaut{" "}
            <Select
              value={model?.id ?? ""}
              disabled={busy || models.length === 0}
              onChange={(e) =>
                void api("/api/clips/default-model", json("PUT", { model: e.target.value })).then(onModels, fail)
              }
            >
              {models.map((m) => (
                <option key={m.id} value={m.id} disabled={!m.key_set}>
                  {m.label}
                  {m.key_set ? "" : " · clé manquante"}
                </option>
              ))}
            </Select>
          </label>
          <span className="small" id="animate-choice">
            Clips IA :
          </span>
          <span role="group" aria-labelledby="animate-choice" className="actions">
            <Button size="small" disabled={busy} onClick={() => selectScenes(null)}>
              Toutes
            </Button>
            <Button size="small" disabled={busy} onClick={() => selectScenes([])}>
              Aucune
            </Button>
            <Button size="small"
              disabled={busy || scenes.every((s) => s.clip?.status !== "missing")}
              onClick={() => selectScenes(scenes.filter((s) => s.clip?.status === "missing").map((s) => s.index))}
            >
              Seulement les scènes sans clip
            </Button>
          </span>
          {pending.length ? (
            <Button size="small"
              disabled={busy || !model?.key_set}
              title="Reprend la tâche déjà lancée chez le fournisseur : rien n'est payé deux fois."
              onClick={() =>
                task("Reprendre les clips en attente", (confirmed) =>
                  api<JobView>(`${base}/jobs`, json("POST", { action: "animate", model: model?.id, confirmed })),
                )
              }
            >
              Reprendre les clips en attente ({pending.length})
            </Button>
          ) : null}
        </div>
      </div>

      {play ? (
        <PreviewPlayer
          key={`${play.from ?? "all"}-${play.to ?? "all"}`}
          run={run}
          detail={detail}
          from={play.from}
          to={play.to}
          autoplay
          voiceStale={voiceStale}
          onScene={choose}
          onClose={() => setPlay(null)}
        />
      ) : null}
      <div className="strip-row">
        {sheet ? null : (
          <ol className="filmstrip" aria-label="Scènes de la vidéo" ref={strip}>
            {scenes.map((s) => (
              <li key={s.index}>{tile(s, false)}</li>
            ))}
          </ol>
        )}
        <Button size="small" onClick={() => setPlay({})}>
          Lire toute la vidéo
        </Button>
        <Button size="small" aria-pressed={sheet} onClick={() => onSheet?.(!sheet)}>
          {sheet ? "Revenir à une scène" : "Voir la planche"}
        </Button>
      </div>

      {sheet ? (
        <section className="contact-sheet" aria-label="Planche des scènes">
          <div className="actions sheet-filters" role="group" aria-label="Filtres de la planche">
            {filterChoices.map(([id, label, n]) => (
              <Button
                key={id} size="small"
                aria-pressed={filter === id}
                onClick={() => setFilter(id)}
              >
                {label} ({n})
              </Button>
            ))}
            {castChoices.length > 0 ? (
              <label className="small">
                Personnage{" "}
                <Select
                  aria-label="Filtrer par personnage"
                  value={character}
                  onChange={(e) => setCharacter(e.target.value)}
                >
                  <option value="">Tous les personnages</option>
                  {castChoices.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.n})
                    </option>
                  ))}
                </Select>
              </label>
            ) : null}
          </div>
          {reference?.image ? (
            <p className="small reference">
              <img
                src={mediaUrl(run, reference.image)}
                alt={`Référence de ${reference.name}`}
                className="reference-image"
              />{" "}
              Référence de {reference.name} : les {shownScenes.length} scènes où il apparaît
            </p>
          ) : null}
          <ol className="sheet-grid" aria-label="Images des scènes">
            {shownScenes.map((s) => (
              <li key={s.index}>{tile(s, true)}</li>
            ))}
          </ol>
          {shownScenes.length === 0 ? <p className="small muted">Aucune scène ne correspond à ce filtre.</p> : null}
        </section>
      ) : null}

      {scene && !sheet ? (
        <ScenePanel
          key={scene.index}
          run={run}
          scene={scene}
          cast={detail.cast ?? []}
          proposal={proposal}
          onRewrite={onRewrite}
          busy={busy}
          drawing={drawing.includes(scene.index)}
          layerStatus={layerStatus}
          taskText={taskText}
          models={models}
          assembly={assembly}
          alerts={alertsOf(scene.index).map((a) => a.message)}
          version={detail.version}
          total={scenes.length}
          previous={position > 0 ? scenes[position - 1].index : null}
          next={position >= 0 && position < scenes.length - 1 ? scenes[position + 1].index : null}
          onChoose={choose}
          onPlayNeighbours={(first, last) => setPlay({ from: first, to: last })}
          onJob={onJob}
          reload={() => {
            reload();
            void loadAssembly();
          }}
          onError={onError}
          task={task}
          onSelect={(checked) => selectOne(scene.index, checked)}
          ambience={ambience}
          onAmbience={setAmbience}
          archiveEnabled={detail.archive_enabled ?? false}
        />
      ) : null}
      {nextWaiting && scene && nextWaiting.index !== scene.index ? (
        <p className="small">
          <LinkButton className="small" onClick={() => choose(nextWaiting.index)}>
            Aller à la prochaine scène à valider (scène {nextWaiting.index + 1})
          </LinkButton>
        </p>
      ) : null}
    </section>
  );
}

interface PanelProps {
  cast: NonNullable<RunDetail["cast"]>;
  proposal?: { scene: number; motion: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  drawing: boolean;
  layerStatus: Record<string, string>;
  taskText: string | null;
  run: string;
  scene: SceneView;
  busy: boolean;
  models: ClipModelView[];
  assembly: Assembly | null;
  alerts: string[];
  version: string | undefined;
  total: number;
  previous: number | null;
  next: number | null;
  onChoose: (index: number) => void;
  /** Plays the rhythm preview from the first to the last scene given (the scene and its neighbours). */
  onPlayNeighbours: (first: number, last: number) => void;
  onJob: (job: JobView) => void;
  reload: () => void;
  onError: (message: string | null) => void;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
  onSelect: (checked: boolean) => void;
  ambience: AmbienceView | null;
  /** Archive pictures are offered (setting « archive.enabled »). */
  archiveEnabled: boolean;
  onAmbience: (view: AmbienceView) => void;
}

/** Typed but not yet saved values, kept outside the component so that leaving the stage does not lose them. */
/** The value of the text draft while the text is not being edited. */
const NOT_EDITING = "\u0000";

/**
 * The typed and not yet saved drafts of the scenes of a run (spoken text, animation): they survive the panel, so the
 * page asks about them even when their scene is not shown (#311).
 */
export function sceneDrafts(run: string, scenes: SceneView[]) {
  return scenes.flatMap((scene) => {
    const key = `${run}:${scene.index}`;
    const fields = [
      { id: `${key}:text`, saved: scene.text, patch: (value: string) => ({ text: value }) },
      { id: `${key}:shot-motion`, saved: scene.shot?.motion ?? "", patch: (value: string) => ({ shot: { motion: value } }) },
    ];
    return fields.flatMap(({ id, saved, patch }) => {
      const entry = drafts.get(id);
      if (!entry || entry.value === saved || entry.value === NOT_EDITING) return [];
      return [{ patch: { index: scene.index, ...patch(entry.value) }, discard: () => void drafts.delete(id) }];
    });
  });
}

function ScenePanel({
  run,
  scene,
  busy,
  drawing,
  layerStatus,
  taskText,
  models,
  assembly,
  alerts,
  version,
  total,
  previous,
  next,
  onChoose,
  onPlayNeighbours,
  reload,
  onError,
  task,
  onJob,
  onSelect,
  cast,
  proposal,
  onRewrite,
  ambience,
  onAmbience,
  archiveEnabled,
}: PanelProps) {
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const i = scene.index;
  const number = i + 1;
  const askText = useConfirmText();
  // The drafts survive a change of scene or stage (only the scene shown is mounted).
  const draftKey = `${run}:${i}`;
  const [draftText, setDraftText] = useDraft(`${draftKey}:text`, NOT_EDITING);
  const text = draftText === NOT_EDITING ? null : draftText;
  const setText = (value: string | null) => setDraftText(value ?? NOT_EDITING);
  const [keyword, setKeyword] = useDraft(`${draftKey}:keyword`, scene.emphasis ?? "");
  const [imagePrompt, setImagePrompt] = useDraft(`${draftKey}:image`, scene.image_prompt ?? "");
  const [motionPrompt, setMotionPrompt] = useDraft(`${draftKey}:motion`, scene.motion_prompt ?? "");
  const [motion, setMotion] = useDraft(`${draftKey}:shot-motion`, scene.shot?.motion ?? "");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [saved, setSaved] = useState<string | null>(null);
  const [mode, setMode] = useState<string | null>(null);
  // The marks to check open large in place of the image (#233): the 2D panel renders them into this element.
  const [marksHost, setMarksHost] = useState<HTMLDivElement | null>(null);
  const [marksOpen, setMarksOpen] = useState(false);
  // Number of versions when the person asked for a redraw (#238): one more means « old and new side by side ».
  const [comparedFrom, setComparedFrom] = useState<number | null>(null);
  const [duration, setDuration] = useDraft(
    `${draftKey}:duration`,
    scene.clip_duration_choice != null ? String(scene.clip_duration_choice) : "",
  );
  const fail = (e: unknown) => onError((e as Error).message);
  const redrawPrice = usePrice(`${base}/plan?action=regenerate&step=visuals&scenes=${i}`, version);

  const patchScript = async (patch: Record<string, unknown>) => {
    onError(null);
    try {
      await api(`${base}/script`, json("PUT", { scenes: [{ index: i, ...patch }] }));
      setSaved("Enregistré");
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const saveText = async () => {
    if (text === null || text === scene.text) return setText(null);
    let cost = "";
    try {
      const plan = await api<Plan>(`${base}/plan?action=regenerate&step=voice`);
      cost = plan.usd_high > 0 ? ` (≈ ${formatUsd(plan.usd_high)})` : "";
    } catch {
      /* the warning is shown without the amount */
    }
    const ok = await askText(
      "Modifier le texte ?",
      `Modifier ce texte refait toute la voix${cost} et peut rendre les montages de plusieurs scènes à revalider.`,
      "Enregistrer",
    );
    if (!ok) return;
    await patchScript({ text });
    setText(null);
  };

  const flip = async (part: Part, action: "validate" | "reopen") => {
    onError(null);
    try {
      await api(`${base}/scenes/${i}/${part}/${action}`, json("POST", {}));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const saveClip = async (body: { model?: string | null; duration?: number | null }) => {
    onError(null);
    try {
      const result = await api<{ warnings?: string[] }>(`${base}/clips/scenes/${i}`, json("PUT", body));
      setWarnings(result.warnings ?? []);
      setSaved("Enregistré");
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const saveAssembly = async (body: Record<string, unknown>) => {
    onError(null);
    try {
      const flash = assembly?.flash_scenes ?? [];
      await api(`${base}/assembly`, json("PUT", { flash_scenes: flash, ...body }));
      setSaved("Enregistré");
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const toggleIn = (list: number[], on: boolean) =>
    (on ? [...new Set([...list, i])] : list.filter((n) => n !== i)).sort((a, b) => a - b);
  const cameraChoice = assembly?.camera_moves?.[String(i)] ?? "auto";
  const effective = assembly?.camera_effective?.[i];
  const is2d = mode === "2d";

  const preview = async () => {
    onError(null);
    try {
      const job = await api<JobView>(`${base}/scenes/${i}/preview`, json("POST", {}));
      onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  const part = (name: Part, label: string, extra?: React.ReactNode) => {
    const state = partState(scene, name);
    const status = state?.status ?? "locked";
    return (
      <Panel
        className="board-part"
        level={3}
        role="group"
        aria-label={`${PART_LABELS[name]} de la scène ${number}`}
        title={label}
        aside={
          <Badge tone={PART_TONES[status]} className={`stage-${status}`}>
            {PART_STATUS_TEXT[status] ?? status}
          </Badge>
        }
      >
        {status === "stale" && state?.stale_reason ? (
          <p className="warn small">À revalider : {state.stale_reason}</p>
        ) : null}
        {status === "failed" && state?.error ? <p className="error small">{state.error}</p> : null}
        {extra}
        <div className="actions">
          {status === "validated" ? (
            <Button size="small" disabled={busy} onClick={() => flip(name, "reopen")}>
              Rouvrir {PART_LABELS[name].toLowerCase()} de la scène {number}
            </Button>
          ) : null}
        </div>
      </Panel>
    );
  };

  // The paid clip settings only concern a scene in the « Clip IA » mode (or with a clip that wins): the server decides.
  const animationShown = scene.animation_shown ?? true;
  const model = models.find((m) => m.id === (scene.clip_model_choice ?? models.find((m) => m.default)?.id));
  const hasClip = !!scene.clip?.media;
  const clipPrice = usePrice(
    animationShown
      ? `${base}/plan?action=${hasClip ? "regenerate&step=clips" : "animate"}&scenes=${i}${model ? `&model=${encodeURIComponent(model.id)}` : ""}`
      : `${base}/plan?action=none`,
    version,
  );
  const costs = Object.entries(scene.cost_by_step ?? {});
  const ownStatuses = PARTS.filter((name) => name !== "animation" || animationShown);

  return (
    <article className="scene scene-panel" aria-label={`Scène ${number}`}>
      <div className="scene-media">
        <div ref={setMarksHost} className="marks-host" />
        {marksOpen ? null : scene.preview && !scene.preview_stale && !drawing ? (
          <video
            key={scene.preview.version}
            className="scene-preview"
            src={mediaUrl(run, scene.preview)}
            controls
            preload="metadata"
            aria-label={`Aperçu animé de la scène ${number}`}
          />
        ) : drawing ? (
          // The old image stays, dimmed, until the new one arrives (never an empty area).
          scene.image ? (
            <>
              <img
                className="scene-image dimmed"
                src={mediaUrl(run, scene.image)}
                alt={`Image clé de la scène ${number} (en cours de dessin)`}
              />
              <span className="small muted">Dessin en cours…</span>
            </>
          ) : (
            <ImageLoading label="Dessin en cours" />
          )
        ) : scene.image ? (
          <img
            key={scene.image.version}
            className="scene-image fade-in"
            src={mediaUrl(run, scene.image)}
            alt={`Image clé de la scène ${number}`}
          />
        ) : (
          <span className="thumb-empty scene-image">
            {is2d ? "Pas d'image clé : cette scène est dessinée par le moteur 2D" : "Cette scène n'a pas d'image clé"}
          </span>
        )}
        {scene.preview && scene.preview_stale && !drawing && !marksOpen ? (
          <p className="small muted">
            L'aperçu animé date d'avant la dernière modification.{" "}
            <Button size="small" disabled={busy} onClick={() => preview()}>
              Aperçu de la scène {number}
            </Button>
          </p>
        ) : null}
      </div>
      <div className="scene-side">
        <header className="scene-head">
          <div className="actions">
            <Button size="small"
              disabled={previous === null}
              onClick={() => previous !== null && onChoose(previous)}
            >
              ← Scène précédente
            </Button>
            <strong>
              Scène {number} / {total}
            </strong>
            <Button size="small"
              disabled={next === null}
              onClick={() => next !== null && onChoose(next)}
            >
              Scène suivante →
            </Button>
          </div>
          <div className="actions">
            {ownStatuses.map((name) => {
              const status = partState(scene, name)?.status ?? "locked";
              return (
                <Badge key={name} tone={PART_TONES[status]} className={`stage-${status}`}>
                  {PART_LABELS[name]} : {PART_STATUS_TEXT[status] ?? status}
                </Badge>
              );
            })}
            {scene.cost_usd != null ? <span className="small muted">{formatUsd(scene.cost_usd)}</span> : null}
          </div>
          <p className="small">
            <Button size="small"
              onClick={() => onPlayNeighbours(previous ?? scene.index, next ?? scene.index)}
            >
              Lire avec les scènes voisines
            </Button>
          </p>
          <p className="small muted">
            {scene.start != null ? `Au temps ${scene.start.toFixed(1)} s · ` : ""}durée{" "}
            {scene.duration != null ? `${scene.duration.toFixed(1)} s` : "–"}
          </p>
        </header>
        <Panel title="Texte lu" level={3}>
        {text === null ? (
          <p className="scene-text">
            {scene.text}{" "}
            <Button size="small" disabled={busy} onClick={() => setText(scene.text)}>
              Modifier le texte
            </Button>
          </p>
        ) : (
          <div>
            <TextArea
              aria-label={`Texte de la scène ${number}`}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <div className="actions">
              <Button variant="primary" size="small" onClick={() => saveText()}>
                Enregistrer le texte
              </Button>
              <Button size="small" onClick={() => setText(null)}>
                Annuler
              </Button>
            </div>
          </div>
        )}
        {alerts.map((message) => (
          <p key={message} className="warn small" role="status">
            ⚠ {message}
          </p>
        ))}
        <p className="small">
          Mot clé :{" "}
          <TextInput
            aria-label={`Mot clé de la scène ${number}`}
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            onBlur={() => keyword !== (scene.emphasis ?? "") && void patchScript({ emphasis: keyword })}
          />{" "}
          {saved ? (
            <span className="small muted" role="status">
              {saved}
            </span>
          ) : null}
        </p>
        </Panel>
        {costs.length ? (
          <p className="small muted">
            Coût de la scène :{" "}
            {costs.map(([step, usd]) => `${STEP_LABELS[step] ?? step} ${formatUsd(usd)}`).join(" · ")}
          </p>
        ) : null}

        <div className="scene-blocks">
          <Panel className="board-block" level={3} role="group" aria-label={`Mouvement de la scène ${number}`} title="Mouvement">
            <Engine2DPanel
              run={run}
              index={i}
              busy={busy}
              reload={reload}
              onError={onError}
              onJob={onJob}
              marksHost={marksHost}
              onMarksOpen={setMarksOpen}
              onMode={setMode}
              layerStatus={layerStatus}
              taskText={taskText}
            />
            {animationShown
              ? part(
                  "animation",
                  "Clip IA",
                  <>
                    <label className="small">
                      <Checkbox
                        checked={scene.selected}
                        disabled={busy}
                        onChange={(e) => onSelect(e.target.checked)}
                      />{" "}
                      Générer le clip IA de cette scène
                    </label>
                    {partState(scene, "animation")?.status === "skipped" ? (
                      <p className="small muted">Scène non animée : l'image reste fixe.</p>
                    ) : null}
                    <label className="small">
                      Modèle{" "}
                      <Select
                        aria-label={`Modèle d'animation de la scène ${number}`}
                        value={scene.clip_model_choice ?? ""}
                        disabled={busy}
                        onChange={(e) => saveClip({ model: e.target.value || null })}
                      >
                        <option value="">Modèle par défaut</option>
                        {models.map((m) => (
                          <option key={m.id} value={m.id} disabled={!m.key_set}>
                            {m.label}
                            {m.key_set ? "" : " · clé manquante"}
                          </option>
                        ))}
                      </Select>
                    </label>{" "}
                    <label className="small">
                      Durée (s){" "}
                      <NumberInput
                        aria-label={`Durée du clip de la scène ${number}`}
                        value={duration}
                        min={model?.min_duration}
                        max={model?.max_duration}
                        disabled={busy}
                        onChange={(e) => setDuration(e.target.value)}
                        onBlur={() => saveClip({ duration: duration === "" ? null : Number(duration) })}
                      />
                    </label>
                    {warnings.map((w) => (
                      <p key={w} className="warn small" role="status">
                        {w}
                      </p>
                    ))}
                    <MotionPlan
                      scene={scene}
                      busy={busy}
                      draft={motion}
                      setDraft={setMotion}
                      proposal={proposal}
                      onRewrite={onRewrite}
                      onSave={patchScript}
                    />
                    <Disclosure title="Prompt complet de l'animation" summaryProps={{ "className": "small" }}>
                    <label className="small">
                      Prompt complet de l'animation{" "}
                      <TextArea
                        value={motionPrompt || scene.motion_prompt_default || ""}
                        onChange={(e) => setMotionPrompt(e.target.value)}
                        onBlur={() =>
                          motionPrompt !== (scene.motion_prompt ?? "") &&
                          void patchScript({ motion_prompt: motionPrompt })
                        }
                      />
                    </label>
                      <div className="actions">
                        <Button size="small"
                          disabled={busy || !scene.motion_prompt}
                          onClick={() => patchScript({ motion_prompt: "" })}
                        >
                          Revenir au prompt d'animation généré
                        </Button>
                      </div>
                    </Disclosure>
                    <div className="actions">
                      <Button size="small"
                        disabled={busy || (!!model && !model.key_set)}
                        onClick={() =>
                          task(`${hasClip ? "Refaire" : "Lancer"} le clip de la scène ${number}`, (confirmed) =>
                            api<JobView>(
                              `${base}/jobs`,
                              json("POST", {
                                action: hasClip ? "regenerate" : "animate",
                                step: hasClip ? "clips" : undefined,
                                scenes: [i],
                                model: model?.id,
                                confirmed,
                              }),
                            ),
                          )
                        }
                      >
                        {hasClip ? "Refaire le clip IA" : "Générer le clip IA"}
                        {clipPrice ? ` · ≈ ${formatUsd(clipPrice)}` : ""}
                      </Button>
                    </div>
                    {scene.clip?.media ? (
                      <video className="clip" src={mediaUrl(run, scene.clip.media)} controls muted preload="none" />
                    ) : null}
                  </>,
                )
              : null}
          </Panel>

          {part(
            "image",
            "Image",
            <>
            <ImagePlan
              base={base}
              scene={scene}
              busy={busy}
              version={version}
              cast={cast}
              onSave={patchScript}
              draftKey={draftKey}
              onSaved={reload}
              onAsk={(title, body) =>
                task(title, (confirmed) =>
                  api<JobView>(`${base}/scenes/${i}/image-text`, json("POST", { ...body, confirmed })),
                )
              }
            />
            <ImageDrop
              url={`${base}/images/scene/${i}`}
              disabled={busy}
              onDone={reload}
              label="Remplacer par un fichier…"
            >
              {is2d ? null : (
                <div className="actions">
                  <Button busy={drawing} size="small"
                    disabled={busy}
                    onClick={() => {
                      setComparedFrom((scene.versions ?? []).length);
                      return task(
                        `${scene.image ? "Redessiner l'image" : "Dessiner l'image clé"} de la scène ${number}`,
                        (confirmed) =>
                          api<JobView>(
                            `${base}/jobs`,
                            json("POST", { action: "regenerate", step: "visuals", scenes: [i], confirmed }),
                          ),
                      );
                    }}
                  >
                    {scene.image ? "Redessiner l'image" : "Dessiner l'image clé"}
                    {redrawPrice ? ` · ≈ ${formatUsd(redrawPrice)}` : ""}
                  </Button>
                </div>
              )}
              <ImageVersions
                run={run}
                kind="scene"
                name={String(i)}
                current={scene.image}
                versions={scene.versions ?? []}
                comparedFrom={comparedFrom}
                busy={busy}
                onDone={reload}
                onDismiss={() => setComparedFrom(null)}
                onError={onError}
              />
              <Disclosure title="Prompt complet de l'image" summaryProps={{ "className": "small" }}>
                <label className="small">
                  Prompt complet de l'image{" "}
                  <TextArea
                    value={imagePrompt || scene.image_prompt_default || ""}
                    onChange={(e) => setImagePrompt(e.target.value)}
                    onBlur={() =>
                      imagePrompt !== (scene.image_prompt ?? "") && void patchScript({ image_prompt: imagePrompt })
                    }
                  />
                </label>
                <div className="actions">
                  <Button size="small"
                    disabled={busy || !scene.image_prompt}
                    onClick={() => patchScript({ image_prompt: "" })}
                  >
                    Revenir au prompt généré
                  </Button>
                </div>
              </Disclosure>
            </ImageDrop>
            {archiveEnabled || scene.archive ? (
              <ArchivePanel base={base} scene={scene} busy={busy} onChanged={reload} onJob={onJob} />
            ) : null}
            </>,
          )}

          {part(
            "montage",
            "Montage",
            <>
              <label className="small">
                Caméra{" "}
                <Select
                  aria-label={`Caméra de la scène ${number}`}
                  value={cameraChoice}
                  disabled={busy || !assembly}
                  onChange={(e) => {
                    const next = { ...(assembly?.camera_moves ?? {}) };
                    if (e.target.value === "auto") delete next[String(i)];
                    else next[String(i)] = e.target.value;
                    void saveAssembly({ camera_moves: next });
                  }}
                >
                  {MOVES.map(([id, label]) => (
                    <option key={id} value={id}>
                      {label}
                    </option>
                  ))}
                </Select>
              </label>
              {effective ? (
                <span className="small muted"> Mouvement : {CAMERA_LABELS[effective] ?? effective}</span>
              ) : null}
              {is2d ? (
                <>
                  {" "}
                  <label className="small">
                    Profondeur{" "}
                    <Select
                      aria-label={`Profondeur de la scène ${number}`}
                      value={assembly?.depth_choices?.[String(i)] ?? "auto"}
                      disabled={busy || !assembly || effective === "none"}
                      onChange={(e) => {
                        const next = { ...(assembly?.depth_choices ?? {}) };
                        if (e.target.value === "auto") delete next[String(i)];
                        else next[String(i)] = e.target.value;
                        void saveAssembly({ depth_choices: next });
                      }}
                    >
                      <option value="auto">
                        Automatique ({(DEPTHS[assembly?.depth_default ?? "soft"] ?? "douce").toLowerCase()})
                      </option>
                      {Object.entries(DEPTHS).map(([id, label]) => (
                        <option key={id} value={id}>
                          {label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  {assembly?.depth_available === false ? (
                    <ModelsOffer
                      offer={(assembly.depth_choices?.[String(i)] ?? assembly.depth_default) !== "flat" && effective !== "none"}
                      onReady={reload}
                    />
                  ) : null}
                </>
              ) : null}
              <div className="actions">
                <label className="small">
                  <Checkbox
                    checked={(assembly?.flash_scenes ?? []).includes(i)}
                    disabled={busy || !assembly}
                    onChange={(e) =>
                      void saveAssembly({ flash_scenes: toggleIn(assembly?.flash_scenes ?? [], e.target.checked) })
                    }
                  />{" "}
                  Flash blanc
                </label>
                {i > 0 ? (
                  <label className="small">
                    <Checkbox
                      checked={(assembly?.transition_scenes ?? []).includes(i)}
                      disabled={busy || !assembly}
                      onChange={(e) =>
                        void saveAssembly({
                          transition_scenes: toggleIn(assembly?.transition_scenes ?? [], e.target.checked),
                        })
                      }
                    />{" "}
                    Transition glissée
                  </label>
                ) : null}
                {i > 0 && assembly?.transition_suggestions?.includes(i) && !assembly.transition_scenes?.length ? (
                  <Button size="small"
                    disabled={busy}
                    onClick={() => saveAssembly({ transition_scenes: assembly.transition_suggestions })}
                  >
                    Transitions aux changements de partie
                  </Button>
                ) : null}
              </div>
              <AmbienceBlock
                run={run}
                scene={i}
                view={ambience}
                busy={busy}
                task={task}
                onChanged={onAmbience}
                onError={onError}
              />
              <div className="actions">
                <Button size="small" disabled={busy} onClick={() => preview()}>
                  Aperçu de la scène {number}
                </Button>
              </div>
            </>,
          )}
        </div>
      </div>
    </article>
  );
}
