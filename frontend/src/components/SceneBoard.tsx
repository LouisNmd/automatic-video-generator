import { useCallback, useEffect, useState } from "react";
import {
  api,
  json,
  mediaUrl,
  type ClipModelView,
  type CostsReport,
  type JobView,
  type LayersSummary,
  type Plan,
  type RunDetail,
  type SceneView,
  type StageState,
} from "../api/client";
import { formatUsd } from "../format";
import { CAMERA_LABELS } from "../labels";
import { useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import { ImageDrop } from "./Editors";
import { ImageLoading } from "./Loading";
import { AssemblyEffects } from "./AssemblyEffects";
import { Engine2DPanel } from "./Engine2DPanel";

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

type Filter = "all" | "to_validate" | "stale" | "failed";
const FILTERS: [Filter, string][] = [
  ["all", "Toutes"],
  ["to_validate", "À valider"],
  ["stale", "À revalider"],
  ["failed", "En échec"],
];

const MOVES: [string, string][] = [
  ["auto", "Automatique"],
  ["in", "Avancée"],
  ["out", "Recul"],
  ["left", "Vers la gauche"],
  ["right", "Vers la droite"],
  ["none", "Aucun mouvement"],
];

interface Assembly {
  flash_scenes: number[];
  whoosh_scenes: number[] | null;
  whoosh_auto: number[];
  camera_moves: Record<string, string> | null;
  camera_effective: string[];
  impact_off_scenes: number[] | null;
  opening_sound?: boolean;
  warnings: string[];
}

const partState = (scene: SceneView, part: Part) => scene.states?.[part];
const isDone = (scene: SceneView) =>
  PARTS.every((part) => ["validated", "skipped"].includes(partState(scene, part)?.status ?? ""));

/** The board replaces the three screens only for a run whose scenes carry their states (older runs keep the old view). */
export function hasBoard(detail: RunDetail): boolean {
  const scenes = detail.scenes ?? [];
  const cast = (detail.stages ?? []).find((s) => s.stage === "cast");
  return (
    scenes.length > 0 &&
    scenes.every((s) => PARTS.every((part) => partState(s, part))) &&
    !!cast &&
    ["validated", "stale"].includes(cast.status) &&
    (detail.stages ?? []).some((s) => s.stage === "keyframes")
  );
}

/**
 * The stages of the stepper when the board is shown: « Images clés » and « Animation » become one « Scènes » step
 * (« 5 / 9 scènes validées »), and the assembly stage is « Assemblage ». The engine decides every status.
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
  else if (done === scenes.length) status = "validated";
  else if (states.includes("to_validate")) status = "to_validate";
  else if (keyframes?.status === "locked") status = "locked";
  const board = {
    ...(keyframes ?? clips),
    stage: "scenes",
    label: "Scènes",
    status,
    detail: `${done} / ${scenes.length} scènes validées`,
    stale_reason: clips?.stale_reason ?? keyframes?.stale_reason ?? null,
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
  /** A scene to open and show (a click in the summary of a drawing task); ``seq`` makes a repeated click count. */
  focusScene?: { index: number; seq: number } | null;
}

/** One screen for every scene: its text, its three parts (image, animation, montage) to validate one by one. */
export function SceneBoard({ detail, busy, models, onJob, reload, onError, onModels, focusScene, drawing = [] }: BoardProps) {
  const run = detail.id;
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const scenes = detail.scenes ?? [];
  const ask = useConfirm();
  const [filter, setFilter] = useState<Filter>("all");
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [assembly, setAssembly] = useState<Assembly | null>(null);
  const [month, setMonth] = useState<CostsReport | null>(null);
  const [layers, setLayers] = useState<LayersSummary | null>(null);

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
  // Opening a scene asked from outside (a click in the report of a task): adjust during render, then scroll.
  const [seenFocus, setSeenFocus] = useState(0);
  if (focusScene && focusScene.seq !== seenFocus) {
    setSeenFocus(focusScene.seq);
    setOpen((o) => ({ ...o, [focusScene.index]: true }));
  }
  useEffect(() => {
    if (!focusScene) return;
    window.setTimeout(
      () => document.querySelector(`[aria-label="Scène ${focusScene.index + 1}"]`)?.scrollIntoView?.({ block: "start" }),
      50,
    );
  }, [focusScene]);
  useEffect(() => {
    api<CostsReport>("/api/costs").then(
      (c) => setMonth(c),
      () => setMonth(null),
    );
  }, [detail.version]);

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

  const select = async (index: number, checked: boolean) => {
    onError(null);
    const chosen = new Set(scenes.filter((s) => s.selected).map((s) => s.index));
    if (checked) chosen.add(index);
    else chosen.delete(index);
    try {
      await api(`${base}/clips/selection`, json("PUT", { scenes: chosen.size === scenes.length ? null : [...chosen].sort((a, b) => a - b) }));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const missingImages = scenes.filter((s) => !s.image).map((s) => s.index);
  const toAnimate = scenes.filter((s) => s.selected && s.clip?.status === "missing").map((s) => s.index);
  const model = models.find((m) => m.default);

  const shown = scenes.filter((s) => {
    if (filter === "all") return true;
    return PARTS.some((part) => partState(s, part)?.status === filter);
  });
  const waiting = scenes.filter((s) => !isDone(s));
  const pending = scenes.filter((s) => s.clip?.status === "pending");

  return (
    <section className="scene-board" aria-label="Tableau de scènes">
      <div className="board-head">
        <p className="small">
          <strong>
            {scenes.filter(isDone).length} / {scenes.length} scènes validées
          </strong>
          {month ? (
            <>
              {" · "}Mois en cours : <strong>{formatUsd(month.month_usd)}</strong>
            </>
          ) : null}
        </p>
        <div className="actions" role="group" aria-label="Filtrer les scènes">
          {FILTERS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={filter === id ? "small primary" : "small"}
              aria-pressed={filter === id}
              onClick={() => setFilter(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="actions">
          <button
            disabled={busy || missingImages.length === 0}
            onClick={() =>
              void task("Dessiner les images manquantes", (confirmed) =>
                api<JobView>(`${base}/jobs`, json("POST", { action: "regenerate", step: "visuals", scenes: missingImages, confirmed })),
              )
            }
          >
            Dessiner les images manquantes
          </button>
          <button
            disabled={busy || !layers || (layers.scenes_to_draw ?? []).length === 0}
            title={
              layers && (layers.scenes_2d ?? []).length === 0
                ? "Aucune scène n'est en moteur 2D."
                : "Dessine d'un coup les calques des scènes en moteur 2D (une confirmation avant tout paiement)."
            }
            onClick={() =>
              void task("Dessiner tous les calques manquants", (confirmed) =>
                api<JobView>(`${base}/layers/draw`, json("POST", { scenes: null, confirmed })),
              )
            }
          >
            Dessiner tous les calques manquants ({layers?.scenes_to_draw?.length ?? 0} scènes)
          </button>
          <button
            disabled={busy || toAnimate.length === 0 || !model?.key_set}
            onClick={() =>
              void task("Animer les scènes cochées", (confirmed) =>
                api<JobView>(`${base}/jobs`, json("POST", { action: "animate", model: model?.id, confirmed })),
              )
            }
          >
            Animer les scènes cochées ({toAnimate.length})
          </button>
        </div>
        <div className="actions">
          <label className="small">
            Modèle d'animation par défaut{" "}
            <select
              value={model?.id ?? ""}
              disabled={busy || models.length === 0}
              onChange={(e) => void api("/api/clips/default-model", json("PUT", { model: e.target.value })).then(onModels, fail)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id} disabled={!m.key_set}>
                  {m.label}
                  {m.key_set ? "" : " · clé manquante"}
                </option>
              ))}
            </select>
          </label>
          <span className="small" id="animate-choice">
            Animer :
          </span>
          <span role="group" aria-labelledby="animate-choice" className="actions">
            <button type="button" className="small" disabled={busy} onClick={() => void selectScenes(null)}>
              Toutes
            </button>
            <button type="button" className="small" disabled={busy} onClick={() => void selectScenes([])}>
              Aucune
            </button>
            <button
              type="button"
              className="small"
              disabled={busy || scenes.every((s) => s.clip?.status !== "missing")}
              onClick={() => void selectScenes(scenes.filter((s) => s.clip?.status === "missing").map((s) => s.index))}
            >
              Seulement les scènes sans clip
            </button>
          </span>
          {pending.length ? (
            <button
              type="button"
              className="small"
              disabled={busy || !model?.key_set}
              title="Reprend la tâche déjà lancée chez le fournisseur : rien n'est payé deux fois."
              onClick={() =>
                void task("Reprendre les clips en attente", (confirmed) =>
                  api<JobView>(`${base}/jobs`, json("POST", { action: "animate", model: model?.id, confirmed })),
                )
              }
            >
              Reprendre les clips en attente ({pending.length})
            </button>
          ) : null}
        </div>
      </div>

      {shown.length === 0 ? <p className="muted">Aucune scène ne correspond à ce filtre.</p> : null}
      <div className="board-cards">
        {shown.map((scene) => (
          <BoardCard
            key={scene.index}
            run={run}
            scene={scene}
            busy={busy}
            drawing={drawing.includes(scene.index)}
            models={models}
            assembly={assembly}
            open={!!open[scene.index]}
            onToggle={() => setOpen((o) => ({ ...o, [scene.index]: !o[scene.index] }))}
            onJob={onJob}
            reload={() => {
              reload();
              void loadAssembly();
            }}
            onError={onError}
            task={task}
            total={scenes.length}
            onSelect={(checked) => void select(scene.index, checked)}
          />
        ))}
      </div>

      <div className="board-bar card">
        <details>
          <summary>Réglages globaux du montage (musique, sons, titre)</summary>
          <AssemblyEffects run={run} scenes={scenes} disabled={busy} notMade={!detail.final} />
        </details>
        {waiting.length ? (
          <p className="small">
            Scènes à valider :{" "}
            {waiting.map((s) => (
              <button
                key={s.index}
                type="button"
                className="link small"
                onClick={() => {
                  setFilter("all");
                  setOpen((o) => ({ ...o, [s.index]: true }));
                }}
              >
                {s.index + 1}{" "}
              </button>
            ))}
          </p>
        ) : null}
      </div>
    </section>
  );
}

interface CardProps {
  drawing: boolean;
  run: string;
  scene: SceneView;
  busy: boolean;
  models: ClipModelView[];
  assembly: Assembly | null;
  open: boolean;
  total: number;
  onToggle: () => void;
  onJob: (job: JobView) => void;
  reload: () => void;
  onError: (message: string | null) => void;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
  onSelect: (checked: boolean) => void;
}

/** Typed but not yet saved values, kept outside the component so that leaving the stage does not lose them. */
/** The value of the text draft while the text is not being edited. */
const NOT_EDITING = "\u0000";
const drafts = new Map<string, { value: string; base: string }>();

/** A text draft: the value typed, else ``initial``; a draft written over an older server value is ignored. */
function useDraft(key: string, initial: string): [string, (value: string) => void] {
  const [, refresh] = useState(0);
  const entry = drafts.get(key);
  const value = entry && entry.base === initial ? entry.value : initial;
  const set = (next: string) => {
    if (next === initial) drafts.delete(key);
    else drafts.set(key, { value: next, base: initial });
    refresh((n) => n + 1);
  };
  return [value, set];
}

function BoardCard({ run, scene, busy, drawing, models, assembly, open, total, onToggle, reload, onError, task, onJob, onSelect }: CardProps) {
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const i = scene.index;
  const number = i + 1;
  const askText = useConfirmText();
  // The drafts survive a change of stage (the card is unmounted when another stage is shown, #225).
  const draftKey = `${run}:${i}`;
  const [draftText, setDraftText] = useDraft(`${draftKey}:text`, NOT_EDITING);
  const text = draftText === NOT_EDITING ? null : draftText;
  const setText = (value: string | null) => setDraftText(value ?? NOT_EDITING);
  const [keyword, setKeyword] = useDraft(`${draftKey}:keyword`, scene.emphasis ?? "");
  const [imagePrompt, setImagePrompt] = useDraft(`${draftKey}:image`, scene.image_prompt ?? "");
  const [motionPrompt, setMotionPrompt] = useDraft(`${draftKey}:motion`, scene.motion_prompt ?? "");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [duration, setDuration] = useDraft(`${draftKey}:duration`, scene.clip_duration_choice != null ? String(scene.clip_duration_choice) : "");
  const fail = (e: unknown) => onError((e as Error).message);

  const patchScript = async (patch: Record<string, unknown>) => {
    onError(null);
    try {
      await api(`${base}/script`, json("PUT", { scenes: [{ index: i, ...patch }] }));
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
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const toggleIn = (list: number[], on: boolean) => (on ? [...new Set([...list, i])] : list.filter((n) => n !== i)).sort((a, b) => a - b);
  const cameraChoice = assembly?.camera_moves?.[String(i)] ?? "auto";
  const effective = assembly?.camera_effective?.[i];
  const whoosh = assembly?.whoosh_scenes ?? assembly?.whoosh_auto ?? [];
  const impactOff = (assembly?.impact_off_scenes ?? []).includes(i);

  const preview = async () => {
    onError(null);
    try {
      const job = await api<JobView>(`${base}/scenes/${i}/preview`, json("POST", {}));
      onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  const part = (name: Part, extra?: React.ReactNode) => {
    const state = partState(scene, name);
    const status = state?.status ?? "locked";
    return (
      <fieldset className="board-part" aria-label={`${PART_LABELS[name]} de la scène ${number}`}>
        <legend>
          {PART_LABELS[name]} <span className={`pill stage-${status}`}>{PART_STATUS_TEXT[status] ?? status}</span>
        </legend>
        {status === "stale" && state?.stale_reason ? <p className="warn small">À revalider : {state.stale_reason}</p> : null}
        {status === "failed" && state?.error ? <p className="error small">{state.error}</p> : null}
        {extra}
        <div className="actions">
          {["to_validate", "stale"].includes(status) ? (
            <button className="small primary" disabled={busy} onClick={() => void flip(name, "validate")}>
              Valider {PART_LABELS[name].toLowerCase()} de la scène {number}
            </button>
          ) : null}
          {status === "validated" ? (
            <button className="small" disabled={busy} onClick={() => void flip(name, "reopen")}>
              Rouvrir {PART_LABELS[name].toLowerCase()} de la scène {number}
            </button>
          ) : null}
        </div>
      </fieldset>
    );
  };

  // The paid clip settings only concern a scene in the « Clip IA » mode (or with a clip that wins): the server decides.
  const animationShown = scene.animation_shown ?? true;
  const model = models.find((m) => m.id === (scene.clip_model_choice ?? models.find((m) => m.default)?.id));
  const costs = Object.entries(scene.cost_by_step ?? {});

  return (
    <article className="scene board-card" aria-label={`Scène ${number}`}>
      <header>
        <button type="button" className="link" aria-expanded={open} onClick={onToggle}>
          <strong>
            Scène {number} / {total}
          </strong>{" "}
          {open ? "▾" : "▸"}
        </button>
        <span className="muted small">{scene.text}</span>
        {PARTS.filter((name) => name !== "animation" || animationShown).map((name) => {
          const status = partState(scene, name)?.status ?? "locked";
          return (
            <span key={name} className={`pill stage-${status}`}>
              {PART_LABELS[name]} : {PART_STATUS_TEXT[status] ?? status}
            </span>
          );
        })}
        {scene.cost_usd != null ? <span className="small muted">{formatUsd(scene.cost_usd)}</span> : null}
      </header>
      {open ? (
        <div className="board-body">
          {text === null ? (
            <p className="scene-text">
              {scene.text}{" "}
              <button className="small" disabled={busy} onClick={() => setText(scene.text)}>
                Modifier le texte
              </button>
            </p>
          ) : (
            <div>
              <textarea aria-label={`Texte de la scène ${number}`} value={text} onChange={(e) => setText(e.target.value)} rows={3} />
              <div className="actions">
                <button className="small primary" onClick={() => void saveText()}>
                  Enregistrer le texte
                </button>
                <button className="small" onClick={() => setText(null)}>
                  Annuler
                </button>
              </div>
            </div>
          )}
          <p className="small">
            Durée : {scene.duration != null ? `${scene.duration.toFixed(1)} s` : "–"} · Mot clé :{" "}
            <input
              aria-label={`Mot clé de la scène ${number}`}
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              onBlur={() => keyword !== (scene.emphasis ?? "") && void patchScript({ emphasis: keyword })}
            />
          </p>
          {costs.length ? (
            <p className="small muted">
              Coût de la scène : {costs.map(([step, usd]) => `${step} ${formatUsd(usd)}`).join(" · ")}
            </p>
          ) : null}

          <Engine2DPanel run={run} index={i} busy={busy} reload={reload} onError={onError} onJob={onJob} />

          {part(
            "image",
            <>
              <ImageDrop url={`${base}/images/scene/${i}`} disabled={busy} onDone={reload}>
                {drawing ? (
                  <>
                    {/* The old image stays, dimmed, until the new one arrives (never an empty area). */}
                    {scene.image ? <img className="dimmed" src={mediaUrl(run, scene.image)} alt={`Image clé de la scène ${number} (en cours de dessin)`} /> : <ImageLoading label="Dessin en cours" />}
                    {scene.image ? <span className="small muted">Dessin en cours…</span> : null}
                  </>
                ) : scene.image ? (
                  <img src={mediaUrl(run, scene.image)} alt={`Image clé de la scène ${number}`} />
                ) : (
                  <span className="thumb-empty">Image manquante</span>
                )}
              </ImageDrop>
              <label className="small">
                Prompt de l'image{" "}
                <textarea
                  rows={3}
                  value={imagePrompt || scene.image_prompt_default || ""}
                  onChange={(e) => setImagePrompt(e.target.value)}
                  onBlur={() => imagePrompt !== (scene.image_prompt ?? "") && void patchScript({ image_prompt: imagePrompt })}
                />
              </label>
              <div className="actions">
                <button className="small" disabled={busy || !scene.image_prompt} onClick={() => void patchScript({ image_prompt: "" })}>
                  Revenir au prompt généré
                </button>
                <button
                  className="small"
                  disabled={busy}
                  onClick={() =>
                    void task(`Redessiner l'image de la scène ${number}`, (confirmed) =>
                      api<JobView>(`${base}/jobs`, json("POST", { action: "regenerate", step: "visuals", scenes: [i], confirmed })),
                    )
                  }
                >
                  Redessiner l'image
                </button>
              </div>
            </>,
          )}

          {animationShown && part(
            "animation",
            <>
              <label className="small">
                <input type="checkbox" checked={scene.selected} disabled={busy} onChange={(e) => onSelect(e.target.checked)} /> Animer cette scène
              </label>
              {partState(scene, "animation")?.status === "skipped" ? (
                <p className="small muted">Scène non animée : l'image reste fixe.</p>
              ) : null}
              <label className="small">
                Modèle{" "}
                <select
                  aria-label={`Modèle d'animation de la scène ${number}`}
                  value={scene.clip_model_choice ?? ""}
                  disabled={busy}
                  onChange={(e) => void saveClip({ model: e.target.value || null })}
                >
                  <option value="">Modèle par défaut</option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id} disabled={!m.key_set}>
                      {m.label}
                      {m.key_set ? "" : " · clé manquante"}
                    </option>
                  ))}
                </select>
              </label>{" "}
              <label className="small">
                Durée (s){" "}
                <input
                  type="number"
                  aria-label={`Durée du clip de la scène ${number}`}
                  value={duration}
                  min={model?.min_duration}
                  max={model?.max_duration}
                  disabled={busy}
                  onChange={(e) => setDuration(e.target.value)}
                  onBlur={() => void saveClip({ duration: duration === "" ? null : Number(duration) })}
                />
              </label>
              {warnings.map((w) => (
                <p key={w} className="warn small" role="status">
                  {w}
                </p>
              ))}
              <label className="small">
                Prompt d'animation{" "}
                <textarea
                  rows={3}
                  value={motionPrompt || scene.motion_prompt_default || ""}
                  onChange={(e) => setMotionPrompt(e.target.value)}
                  onBlur={() => motionPrompt !== (scene.motion_prompt ?? "") && void patchScript({ motion_prompt: motionPrompt })}
                />
              </label>
              <div className="actions">
                <button
                  className="small"
                  disabled={busy}
                  onClick={() =>
                    void task(`Réécrire l'animation (scène ${number})`, (confirmed) =>
                      api<JobView>(`${base}/scenes/${i}/motion`, json("POST", { hint: null, confirmed })),
                    )
                  }
                >
                  Réécrire l'animation
                </button>
                <button
                  className="small"
                  disabled={busy || (!!model && !model.key_set)}
                  onClick={() =>
                    void task(`${scene.clip?.media ? "Refaire" : "Lancer"} le clip de la scène ${number}`, (confirmed) =>
                      api<JobView>(
                        `${base}/jobs`,
                        json("POST", { action: scene.clip?.media ? "regenerate" : "animate", step: scene.clip?.media ? "clips" : undefined, scenes: [i], model: model?.id, confirmed }),
                      ),
                    )
                  }
                >
                  {scene.clip?.media ? "Refaire le clip" : "Animer cette scène"}
                </button>
              </div>
              {scene.clip?.media ? <video className="clip" src={mediaUrl(run, scene.clip.media)} controls muted preload="none" /> : null}
            </>,
          )}

          {part(
            "montage",
            <>
              <label className="small">
                Caméra{" "}
                <select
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
                </select>
              </label>
              {effective ? <span className="small muted"> Mouvement réel : {CAMERA_LABELS[effective] ?? effective}</span> : null}
              <div className="actions">
                <label className="small">
                  <input
                    type="checkbox"
                    checked={(assembly?.flash_scenes ?? []).includes(i)}
                    disabled={busy || !assembly}
                    onChange={(e) => void saveAssembly({ flash_scenes: toggleIn(assembly?.flash_scenes ?? [], e.target.checked) })}
                  />{" "}
                  Flash blanc
                </label>
                <label className="small">
                  <input
                    type="checkbox"
                    checked={whoosh.includes(i)}
                    disabled={busy || !assembly || i === 0}
                    onChange={(e) => void saveAssembly({ whoosh_scenes: toggleIn(whoosh, e.target.checked) })}
                  />{" "}
                  Whoosh à l'entrée
                </label>
                <label className="small">
                  <input
                    type="checkbox"
                    checked={impactOff}
                    disabled={busy || !assembly}
                    onChange={(e) => void saveAssembly({ impact_off_scenes: toggleIn(assembly?.impact_off_scenes ?? [], e.target.checked) })}
                  />{" "}
                  Sans impact sur le mot clé
                </label>
                {i === 0 && (
                  <label className="small">
                    <input
                      type="checkbox"
                      checked={assembly?.opening_sound ?? true}
                      disabled={busy || !assembly}
                      onChange={(e) => void saveAssembly({ opening_sound: e.target.checked })}
                    />{" "}
                    Bruitage bref sur l'action de l'ouverture
                  </label>
                )}
              </div>
              <div className="actions">
                <button className="small" disabled={busy} onClick={() => void preview()}>
                  Aperçu de la scène {number}
                </button>
              </div>
              {scene.preview ? <video className="clip" src={mediaUrl(run, scene.preview)} controls preload="none" /> : null}
            </>,
          )}
        </div>
      ) : null}
    </article>
  );
}
