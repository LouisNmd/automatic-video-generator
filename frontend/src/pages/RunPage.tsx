import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  json,
  mediaUrl,
  type ClipModelView,
  type FactcheckFixed,
  type JobView,
  type Plan,
  type RunDetail,
  type SceneView,
  type ScriptSaved,
  type StageResult,
  type StageState,
} from "../api/client";
import { useConfirm, useConfirmText, withConfirmation } from "../components/Confirm";
import { SceneBoard, boardStages, hasBoard } from "../components/SceneBoard";
import { AssemblyEffects } from "../components/AssemblyEffects";
import { FactcheckPanel } from "../components/FactcheckPanel";
import { HookPanel } from "../components/HookPanel";
import { ImageDrop, LookEditor, SavedNotice, TextsEditor } from "../components/Editors";
import { JobPanel } from "../components/JobPanel";
import { PublishKit } from "../components/PublishKit";
import { ResultsBlock } from "../components/ResultsBlock";
import { QualityPanel } from "../components/QualityPanel";
import { STAGE_STATUS_TEXT, Stepper } from "../components/Stepper";
import { StepBadges } from "../components/StepBadges";
import { STEP_LABELS, formatDate, formatUsd, sceneNumber } from "../format";
import { activeIndex, clock, flattenWords } from "../timeline";
import { BEAT_LABELS, CAMERA_LABELS } from "../labels";
import { ScriptReader } from "../components/ScriptReader";

const IMAGE_KINDS: Record<string, string> = {
  generated: "générée",
  manual: "déposée à la main",
  missing: "manquante",
};

const CLIP_STATUS: Record<string, string> = {
  done: "clip prêt",
  manual: "clip déposé à la main",
  pending: "clip en cours chez le fournisseur",
  missing: "pas de clip",
};

/** Checklist ticks are kept in the interface only (this browser), never in the run. */
function useChecklist(run: string) {
  const key = `checklist:${run}`;
  const [ticked, setTicked] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(window.localStorage.getItem(key) ?? "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });
  const toggle = (id: string) =>
    setTicked((current) => {
      const next = { ...current, [id]: !current[id] };
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* storage unavailable: kept in memory */
      }
      return next;
    });
  return [ticked, toggle] as const;
}

/** The voice-over with the text highlighted word by word; a click on a scene plays from its start. */
export function VoicePlayer({
  run,
  detail,
  seekRef,
}: {
  run: string;
  detail: RunDetail;
  seekRef: React.MutableRefObject<((t: number) => void) | null>;
}) {
  const audio = useRef<HTMLAudioElement>(null);
  const [time, setTime] = useState(-1);
  const words = useMemo(() => flattenWords(detail.scenes ?? []), [detail.scenes]);
  const current = activeIndex(words, time);

  useEffect(() => {
    let frame = 0;
    const tick = () => {
      if (audio.current) setTime(audio.current.currentTime);
      frame = requestAnimationFrame(tick);
    };
    const element = audio.current;
    const start = () => (frame = requestAnimationFrame(tick));
    const stop = () => cancelAnimationFrame(frame);
    element?.addEventListener("play", start);
    element?.addEventListener("pause", stop);
    element?.addEventListener("seeked", () => element && setTime(element.currentTime));
    return () => {
      stop();
      element?.removeEventListener("play", start);
      element?.removeEventListener("pause", stop);
    };
  }, []);

  useEffect(() => {
    seekRef.current = (t: number) => {
      if (!audio.current) return;
      audio.current.currentTime = t;
      setTime(t);
      const playing = audio.current.play() as Promise<void> | undefined;
      playing?.catch(() => undefined);
    };
  }, [seekRef]);

  if (!detail.voice) return <p className="muted">Pas encore de voix.</p>;
  return (
    <div className="voice">
      <audio ref={audio} controls preload="metadata" src={mediaUrl(run, detail.voice)} />
      <p className="karaoke" aria-label="Texte lu">
        {words.length === 0 ? <span className="muted">Pas de minutage des mots.</span> : null}
        {words.map((w, i) => (
          <span
            key={`${w.start}-${i}`}
            className={i === current ? "word word-active" : i < current ? "word word-past" : "word"}
            data-scene={w.scene}
            onClick={() => seekRef.current?.(w.start)}
          >
            {w.text}{" "}
          </span>
        ))}
      </p>
    </div>
  );
}

interface RunActionBody {
  action: "resume" | "regenerate" | "animate" | "assemble";
  step?: "script" | "factcheck" | "voice" | "visuals" | "captions" | "clips";
  scenes?: number[];
  accept_factcheck?: boolean;
  /** Animation model of the clips (``/api/clips/models``); the default one when absent. */
  model?: string;
}

/** Price of a model, in the French notation used everywhere else ("0,1413 $/s"). */
function modelPrice(model: ClipModelView): string {
  return `${model.price_per_second.toFixed(4).replace(".", ",")} $/s`;
}

/** The animation model chosen in the panel, and the labels of the models that made the clips. */
interface Animation {
  model: ClipModelView | undefined;
  label: (id: string) => string;
}

interface SceneActions {
  busy: boolean;
  castIds: string[];
  run: (body: RunActionBody, title: string, warning?: string) => void;
  saved: (saved: ScriptSaved) => void;
  reload: () => void;
  /** Asked before replacing a key frame when its stage is validated (false cancels). */
  guard: () => Promise<boolean>;
  /** Opens the texts editor (script stage) for this scene. */
  editTexts: (scene: number) => void;
}

/** The "animate this scene" checkbox of a scene card. */
interface SceneSelect {
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}

function SceneCard({
  run,
  scene,
  onPlay,
  actions,
  select,
  animation,
}: {
  run: string;
  scene: SceneView;
  onPlay: (t: number) => void;
  actions?: SceneActions;
  select?: SceneSelect;
  animation?: Animation;
}) {
  const clip = scene.clip;
  const image = (
    <>
      {scene.image ? <img src={mediaUrl(run, scene.image)} alt={`Image clé de la scène ${scene.index}`} /> : <span className="thumb-empty">Image manquante</span>}
      <span className={`badge badge-${scene.image_kind}`}>{IMAGE_KINDS[scene.image_kind ?? "missing"]}</span>
    </>
  );
  return (
    <article className="scene" aria-label={`Scène ${scene.index}`}>
      <div className="scene-media">
        {actions ? (
          <ImageDrop
            url={`/api/runs/${encodeURIComponent(run)}/images/scene/${scene.index}`}
            disabled={actions.busy}
            onDone={actions.reload}
            beforeSave={actions.guard}
          >
            {image}
          </ImageDrop>
        ) : (
          image
        )}
      </div>
      <div className="scene-body">
        <header>
          <strong>Scène {sceneNumber(scene.index)}</strong>
          {select ? (
            <label className="scene-select small">
              <input
                type="checkbox"
                checked={select.checked}
                disabled={select.disabled}
                onChange={(e) => select.onChange(e.target.checked)}
              />
              Animer cette scène
              {scene.clip?.status === "pending" ? <span className="muted"> (en cours chez le fournisseur)</span> : null}
              {select.checked ? null : <span className="muted"> (image fixe)</span>}
            </label>
          ) : null}
          {scene.beat ? <span className="pill">{BEAT_LABELS[scene.beat] ?? scene.beat}</span> : null}
          {scene.start !== null && scene.start !== undefined ? (
            <button className="link" onClick={() => onPlay(scene.start ?? 0)}>
              ▶ {clock(scene.start)} ({(scene.duration ?? 0).toFixed(1)} s)
            </button>
          ) : null}
        </header>
        <p className="scene-text">{scene.text}</p>
        {scene.shot ? (
          <dl className="shot">
            <dt>Image de départ</dt>
            <dd>{scene.shot.frame}</dd>
            <dt>Animation</dt>
            <dd>{scene.shot.motion || "non écrite : ancien prompt à petits mouvements"}</dd>
            <dt>Caméra</dt>
            <dd>{CAMERA_LABELS[scene.shot.camera ?? ""] ?? scene.shot.camera}</dd>
            <dt>Lumière</dt>
            <dd>{scene.shot.light}</dd>
            <dt>Personnages</dt>
            <dd>{(scene.shot.characters ?? []).join(", ") || "aucun"}</dd>
          </dl>
        ) : (
          <p className="muted small">Pas de plan (script d'avant le format dessin animé).</p>
        )}
        {scene.prompt ? (
          <details>
            <summary className="small">Prompt envoyé</summary>
            <pre className="prompt">{scene.prompt}</pre>
          </details>
        ) : null}
        <p className="small">
          <span className={`pill clip-${clip?.status}`}>{CLIP_STATUS[clip?.status ?? "missing"]}</span>
          {clip?.duration ? ` ${clip.duration.toFixed(1)} s` : ""}
          {clip?.task_id && clip.status === "pending" ? <span className="muted"> tâche {clip.task_id}</span> : null}
          {clip?.model ? <span className="muted"> · fait avec {animation?.label(clip.model) ?? clip.model}</span> : null}
        </p>
        {clip?.warning ? (
          <p className="small" role="status">
            <span className="warn">{clip.warning}</span>
          </p>
        ) : null}
        {clip?.media ? <video className="clip" src={mediaUrl(run, clip.media)} controls muted preload="none" /> : null}
        {clip?.media && clip.model && animation?.model && clip.model !== animation.model.id && actions ? (
          <p className="small">
            <span className="warn">déjà animée avec {animation.label(clip.model)}, conservée</span>{" "}
            <button
              className="small"
              disabled={actions.busy || !animation.model.key_set}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "clips", scenes: [scene.index], model: animation.model?.id },
                  `Refaire le clip de la scène ${scene.index} avec ${animation.model?.label}`,
                  "Un nouveau clip est payé, l'ancien reste sur le disque.",
                )
              }
            >
              Refaire avec {animation.model.label}
            </button>
          </p>
        ) : null}
        {actions ? (
          <div className="actions scene-actions">
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run({ action: "regenerate", step: "visuals", scenes: [scene.index] }, `Redessiner l'image de la scène ${scene.index}`)
              }
            >
              Refaire l'image
            </button>
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "clips", scenes: [scene.index], model: animation?.model?.id },
                  `Refaire le clip de la scène ${scene.index}`,
                )
              }
            >
              Refaire le clip
            </button>
            <button disabled={actions.busy} onClick={() => actions.editTexts(scene.index)}>
              Modifier les textes de cette scène
            </button>
            <button
              disabled={actions.busy}
              onClick={() =>
                actions.run(
                  { action: "regenerate", step: "voice", scenes: [scene.index] },
                  "Refaire la voix",
                  "La voix est lue d'une seule prise : c'est toute la voix qui sera refaite, pas seulement cette scène.",
                )
              }
            >
              Refaire la voix
            </button>
          </div>
        ) : null}
      </div>
    </article>
  );
}

export function RunPage({ id, stage }: { id: string; stage?: string }) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ticked, toggle] = useChecklist(id);
  const seek = useRef<((t: number) => void) | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState<ScriptSaved | null>(null);
  const [editingTexts, setEditingTexts] = useState(false);
  const [editingLook, setEditingLook] = useState<string | null>(null);
  const [jobRunning, setJobRunning] = useState(false);
  const [focusScene, setFocusScene] = useState<{ index: number; seq: number } | null>(null);
  const [legacy, setLegacy] = useState(false);
  // The scene whose animation Claude is rewriting, and the proposal it gave back (kept in the draft, not saved).
  const [rewriting, setRewriting] = useState<number | null>(null);
  const [proposal, setProposal] = useState<{ scene: number; motion: string; seq: number } | null>(null);
  const ask = useConfirm();
  const askText = useConfirmText();
  const [models, setModels] = useState<ClipModelView[]>([]);
  const [pickedModel, setPickedModel] = useState<string | null>(null);
  const [plans, setPlans] = useState<{ key: string; plan: Plan | null } | null>(null);

  const loadModels = useCallback(
    () =>
      api<ClipModelView[]>("/api/clips/models").then(
        (list) => setModels(Array.isArray(list) ? list : []),
        () => setModels([]),
      ),
    [],
  );

  useEffect(() => {
    void loadModels();
  }, [loadModels]);

  // The animation model: the one picked in the panel, else the default one (clips.model).
  const model = models.find((m) => m.id === (pickedModel ?? models.find((m) => m.default)?.id));
  const modelId = model?.id ?? null;

  // What "Animer" would pay with this model for the current selection (the server's plan; clips already made are kept).
  const planKey = `${modelId}|${detail?.version ?? ""}`;
  useEffect(() => {
    if (!modelId || !detail) return;
    const key = `${modelId}|${detail.version}`;
    api<Plan>(`/api/runs/${encodeURIComponent(id)}/plan?action=animate&model=${encodeURIComponent(modelId)}`).then(
      (p) => setPlans({ key, plan: p }),
      () => setPlans({ key, plan: null }),
    );
  }, [id, modelId, detail]);
  const plan = plans && plans.key === planKey ? plans.plan : null;

  // The validation stages: the one shown is the one picked, else the first one not validated yet.
  const [picked, setPicked] = useState<string | null>(stage ?? null);
  const [nextPlan, setNextPlan] = useState<{ key: string; plan: Plan | null } | null>(null);
  const stages: StageState[] = detail?.stages ?? [];
  // A stage that does not apply (« skipped ») is never opened by itself (#224).
  const firstOpen =
    stages.find((s) => s.status !== "validated" && s.status !== "skipped")?.stage ?? stages[stages.length - 1]?.stage ?? null;
  const current = picked && stages.some((s) => s.stage === picked) ? picked : firstOpen;
  const boardMode = !!detail && !legacy && hasBoard(detail);
  const inBoard = boardMode && (current === "keyframes" || current === "clips");
  const viewStages = boardMode ? boardStages(stages, detail?.scenes ?? []) : stages;
  const viewCurrent = inBoard ? "scenes" : current;
  const currentIndex = stages.findIndex((s) => s.stage === current);
  // The title carries the number and the name the stepper shows: the same list feeds both (#224).
  const viewIndex = viewStages.findIndex((s) => s.stage === viewCurrent);
  const viewStageTitle = viewIndex >= 0 ? `${viewIndex + 1}. ${viewStages[viewIndex].label}` : "";
  const currentState = currentIndex >= 0 ? stages[currentIndex] : null;
  // A stage that does not apply to this video (« Accroche » switched off, or a run made before it) is passed.
  const nextStage = currentIndex >= 0 ? (stages.slice(currentIndex + 1).find((s) => s.status !== "skipped")?.stage ?? null) : null;
  const manualNext = nextStage === "clips" || nextStage === "hook";
  const nextKey = `${nextStage}|${modelId ?? ""}|${detail?.version ?? ""}`;
  useEffect(() => {
    // What the next stage would pay, shown on « Valider et continuer » before the click.
    if (!nextStage || nextStage === "publish") return;
    const key = `${nextStage}|${modelId ?? ""}|${detail?.version ?? ""}`;
    const model = modelId ? `&model=${encodeURIComponent(modelId)}` : "";
    api<Plan>(`/api/runs/${encodeURIComponent(id)}/plan?stage=${encodeURIComponent(nextStage)}${model}`).then(
      (p) => setNextPlan({ key, plan: p }),
      () => setNextPlan({ key, plan: null }),
    );
  }, [id, nextStage, modelId, detail?.version]);
  const nextCost = nextPlan && nextPlan.key === nextKey ? nextPlan.plan : null;
  useEffect(() => {
    // The stage shown is kept in the address, so that reloading or going back shows the same one.
    if (!current || stages.length === 0) return;
    const hash = `#/run/${encodeURIComponent(id)}/${current}`;
    if (window.location.hash !== hash) window.history.replaceState(null, "", hash);
  }, [id, current, stages.length]);

  const load = useCallback(
    () =>
      api<RunDetail>(`/api/runs/${encodeURIComponent(id)}`).then(
        (d) => {
          setDetail(d);
          setError(null);
        },
        (e: Error) => setError(e.message),
      ),
    [id],
  );

  useEffect(() => {
    // A task of this run started earlier (another page, before a reload) is followed again.
    api<JobView[]>(`/api/jobs?run=${encodeURIComponent(id)}`).then(
      (jobs) => {
        const running = jobs.find((j) => j.status === "running");
        if (running) {
          setJobId(running.id);
          setJobRunning(true);
        }
      },
      () => undefined,
    );
  }, [id]);

  useEffect(() => {
    load();
    if (typeof EventSource === "undefined") return;
    const source = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
    source.addEventListener("changed", () => load());
    return () => source.close();
  }, [id, load]);

  if (error) return <p className="error">{error}</p>;
  if (!detail) return <p className="muted">Chargement…</p>;

  const [low, high] = detail.target_duration ?? [];
  const duration = detail.duration ?? null;
  const outOfTarget = duration !== null && low !== undefined && (duration < low || duration > high);
  const play = (t: number) => seek.current?.(t);
  const busy = jobRunning || !!detail.locked;

  // The clip selection: which scenes "Animer" and "Assembler" pay for and animate.
  const scenesList = detail.scenes ?? [];
  const chosen = scenesList.filter((s) => s.selected).map((s) => s.index);
  const noClip = scenesList.filter((s) => s.clip?.status === "missing").map((s) => s.index);
  const pendingScenes = scenesList.filter((s) => s.clip?.status === "pending").map((s) => s.index);
  const sceneWord = (n: number) => `${n} scène${n > 1 ? "s" : ""}`;
  const animation: Animation = { model, label: (id) => models.find((m) => m.id === id)?.label ?? id };


  /** Saves the selection (null = every scene). A scene whose clip is running stays selected. */
  const selectScenes = async (scenes: number[] | null) => {
    setActionError(null);
    const body = scenes === null ? null : [...new Set([...scenes, ...pendingScenes])].sort((a, b) => a - b);
    try {
      await api<Plan>(`/api/runs/${encodeURIComponent(id)}/clips/selection`, json("PUT", { scenes: body }));
      load();
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const selectOne = (index: number, checked: boolean) => {
    const current = new Set(chosen);
    if (checked) current.add(index);
    else current.delete(index);
    void selectScenes(current.size === scenesList.length ? null : [...current]);
  };

  /** Makes the picked model the default one (``clips.model`` in the app's settings). Nothing is paid. */
  const setDefaultModel = async () => {
    if (!model) return;
    setActionError(null);
    try {
      await api("/api/clips/default-model", json("PUT", { model: model.id }));
      setPickedModel(null);
      await loadModels();
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const labelOf = (name: string | null) => stages.find((s) => s.stage === name)?.label ?? name ?? "";

  /** Validates the stage shown; with a next stage, it is started at once (its cost confirmed first). */
  const validateCurrent = async (acceptFactcheck = false) => {
    if (!current || !currentState) return;
    const title = nextStage
      ? `Valider « ${currentState.label} » et lancer « ${labelOf(nextStage)} »`
      : `Valider « ${currentState.label} »`;
    setActionError(null);
    try {
      const result = await withConfirmation(
        ask,
        title,
        (confirmed) =>
          api<StageResult>(
            `/api/runs/${encodeURIComponent(id)}/stages/${current}/validate`,
            json("POST", { continue: nextStage !== null, accept_factcheck: acceptFactcheck, model: modelId, confirmed }),
          ),
        acceptFactcheck ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
      );
      if (result) {
        if (result.job) {
          setJobId(result.job.id);
          setJobRunning(true);
        }
        setPicked(nextStage ?? current);
        load();
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  /** Makes (or makes again) a stage whose earlier stages are validated. */
  const runStage = async (stage: string) => {
    setActionError(null);
    try {
      const job = await withConfirmation(ask, `Lancer « ${labelOf(stage)} »`, (confirmed) =>
        api<JobView>(`/api/runs/${encodeURIComponent(id)}/stages/${stage}/run`, json("POST", { model: modelId, confirmed })),
      );
      if (job) {
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const runAction = async (body: RunActionBody, title: string, warning?: string) => {
    setActionError(null);
    try {
      const job = await withConfirmation(
        ask,
        title,
        (confirmed) => api<JobView>(`/api/runs/${encodeURIComponent(id)}/jobs`, json("POST", { ...body, confirmed })),
        warning,
      );
      if (job) {
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const reviewScript = async () => {
    setActionError(null);
    try {
      const job = await withConfirmation(ask, "Relire le script", (confirmed) =>
        api<JobView>(`/api/runs/${encodeURIComponent(id)}/script/review`, json("POST", { confirmed })),
      );
      if (job) {
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const rewriteForDuration = async ([low, high]: [number, number]) => {
    setActionError(null);
    try {
      const job = await withConfirmation(ask, `Réécrire le script en ${low}-${high} s`, (confirmed) =>
        api<JobView>(
          `/api/runs/${encodeURIComponent(id)}/jobs`,
          json("POST", { action: "regenerate", step: "script", duration: [low, high], confirmed }),
        ),
      );
      if (job) {
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const rewriteMotion = async (scene: number, hint: string) => {
    setActionError(null);
    try {
      const job = await withConfirmation(ask, `Réécrire l'animation (scène ${scene + 1})`, (confirmed) =>
        api<JobView>(
          `/api/runs/${encodeURIComponent(id)}/scenes/${scene}/motion`,
          json("POST", { hint: hint.trim() || null, confirmed }),
        ),
      );
      if (job) {
        setRewriting(scene);
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const redraw = async (castId: string) => {
    setActionError(null);
    try {
      const plan = await withConfirmation(ask, `Redessiner ${castId}`, (confirmed) =>
        api<Plan>(`/api/runs/${encodeURIComponent(id)}/images/cast/${encodeURIComponent(castId)}?confirmed=${confirmed}`, {
          method: "DELETE",
        }),
      );
      if (plan) {
        setSaved({ check: { valid: true, problems: [], duration: null, error: null }, plan });
        load();
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  const onFactcheckFixed = (result: FactcheckFixed) => {
    setNotice((result.warnings ?? []).join(" ") || null);
    load();
  };

  const onSaved = (result: ScriptSaved) => {
    setSaved(result);
    load();
  };

  /**
   * Before saving a change to a stage that is already validated, while a later one is validated too: says what
   * will happen. Only the engine decides which stages become « à revalider ».
   */
  const guardEdit = (stageName: string) => async () => {
    const index = stages.findIndex((s) => s.stage === stageName);
    if (index < 0 || stages[index].status !== "validated") return true;
    if (!stages.slice(index + 1).some((s) => s.status === "validated")) return true;
    return askText(
      "Enregistrer ?",
      "Les étapes suivantes qui dépendent de ce changement passeront à revalider.",
      "Enregistrer",
    );
  };

  const sceneActions: SceneActions = {
    guard: guardEdit("keyframes"),
    editTexts: () => {
      setPicked("script");
      setEditingTexts(true);
    },
    busy,
    castIds: (detail.cast ?? []).map((c) => c.id),
    run: (body, title, warning) => void runAction(body, title, warning),
    saved: onSaved,
    reload: load,
  };

  /** A stage's panel is shown when it is the stage picked (all of them when the run has no stages yet). */
  const panel = (base: string, ...names: string[]) =>
    stages.length === 0 || names.includes(current ?? "") ? base : `${base} stage-closed`;
  const canValidate = currentState !== null && current !== "publish" && ["to_validate", "stale"].includes(currentState.status);
  const canRun = currentState !== null && current !== "publish" && ["ready", "failed", "stale"].includes(currentState.status);

  return (
    <article className="run-page">
      <p>
        <a href="#/">← Vidéos</a>
      </p>
      <header className="page-header">
        <div>
          <h2>{detail.title || detail.topic || detail.id}</h2>
          <p className="muted">
            {detail.topic} · {formatDate(detail.created_at)} · <code>{detail.id}</code>
          </p>
        </div>
        <button onClick={() => api("/api/app/open", json("POST", { run: detail.id }))}>Ouvrir dans le Finder</button>
      </header>

      <section className="card actions-bar" aria-label="Étape en cours">
        {stages.length ? (
          <Stepper
            stages={viewStages}
            current={viewCurrent}
            onSelect={(name) => setPicked(name === "scenes" ? "keyframes" : name)}
          />
        ) : (
          <StepBadges steps={detail.steps ?? {}} />
        )}
        {legacy && detail && hasBoard(detail) ? (
          <p className="small">
            <button type="button" className="link" onClick={() => setLegacy(false)}>
              Revenir au tableau de scènes
            </button>
          </p>
        ) : null}
        {currentState ? (
          <div className="stage-head">
            <h3>
              {viewStageTitle}{" "}
              <span className={`pill stage-${currentState.status}`}>
                {STAGE_STATUS_TEXT[currentState.status] ?? currentState.status}
              </span>
            </h3>
            {currentState.status === "stale" ? <p className="warn small">À revalider : {currentState.stale_reason}</p> : null}
            {currentState.status === "validated" ? (
              <p className="small muted">
                Cette étape est validée. Si vous la modifiez, les étapes suivantes concernées devront être revalidées.
              </p>
            ) : null}
            {currentState.status === "locked" ? <p className="small muted">Validez d'abord l'étape précédente.</p> : null}
            {currentState.error ? <p className="error small">{currentState.error}</p> : null}
            <div className="actions" hidden={inBoard}>
              {canValidate && current !== "clips" ? (
                <button className="primary" disabled={busy} onClick={() => void validateCurrent(false)}>
                  {nextStage === "clips"
                    ? "Valider et choisir les scènes à animer"
                    : nextStage === "hook"
                      ? "Valider et choisir l'accroche"
                      : nextStage
                      ? "Valider et continuer"
                      : "Valider"}
                  {!manualNext && nextCost?.paid ? ` · ${formatUsd(nextCost.usd_high)}` : ""}
                </button>
              ) : null}
              {canValidate && current === "factcheck" && (detail.factcheck?.false_count ?? 0) > 0 ? (
                <>
                  <button disabled={busy} onClick={() => void validateCurrent(true)}>
                    Maintenir le texte et continuer
                  </button>
                  <button disabled={busy} onClick={() => setPicked("script")}>
                    Corriger le script
                  </button>
                </>
              ) : null}
              {canRun && current && current !== "clips" && current !== "assemble" && current !== "hook" ? (
                <button disabled={busy} onClick={() => void runStage(current)}>
                  {currentState.status === "ready" ? "Lancer" : "Relancer"}
                </button>
              ) : null}
            </div>
            <QualityPanel warnings={detail.quality ?? []} stage={current} />
          </div>
        ) : null}
        <details className="advanced">
          <summary className="small">Autres actions</summary>
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => runAction({ action: "resume" }, "Reprendre")}>
            Reprendre
          </button>
          <button
            disabled={busy || chosen.length === 0 || !model?.key_set}
            onClick={() => runAction({ action: "animate", model: model?.id }, `Animer ${sceneWord(chosen.length)}`)}
          >
            Animer {sceneWord(chosen.length)}
          </button>
          <button disabled={busy} onClick={() => runAction({ action: "assemble" }, "Assembler la vidéo")}>
            Assembler
          </button>
          {busy && !jobId ? <span className="muted small">Une autre commande travaille sur ce run.</span> : null}
        </div>
        <p className="small muted">
          Reprendre applique vos corrections (seul ce qui a changé est refait) ; Animer fait les clips des scènes cochées (payant) ;
          Assembler anime les scènes cochées si besoin puis monte la vidéo : les autres restent des images fixes.
        </p>
              </details>
        {actionError ? <p className="error small">{actionError}</p> : null}
        {notice ? <p className="warn small">{notice}</p> : null}
        <SavedNotice saved={saved} />
      </section>

      {jobId ? (
        <JobPanel
          key={jobId}
          jobId={jobId}
          onOpenScene={(index) => setFocusScene({ index, seq: Date.now() })}
          onEnd={(finished) => {
            setJobRunning(false);
            const motions = (finished.result as { motions?: Record<string, string> } | null)?.motions;
            if (rewriting !== null && motions?.[String(rewriting)]) {
              setProposal({ scene: rewriting, motion: motions[String(rewriting)], seq: Date.now() });
            }
            setRewriting(null);
            load();
          }}
          onResume={(accept) =>
            runAction(
              { action: "resume", accept_factcheck: accept },
              accept ? "Maintenir le texte malgré la vérification" : "Reprendre",
              accept ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
            )
          }
        />
      ) : null}

      <section className="card summary">
        <p>
          Coût : <strong>{detail.cost_usd !== null && detail.cost_usd !== undefined ? formatUsd(detail.cost_usd) : "aucun appel enregistré"}</strong>
          {" · "}Durée : <strong className={outOfTarget ? "error" : ""}>{duration !== null ? `${duration.toFixed(1)} s` : "–"}</strong>
          {low !== undefined ? <span className="muted"> (cible {low}-{high} s)</span> : null}
          {detail.voice_engine ? (
            <>
              {" · "}Voix :{" "}
              {detail.voice_engine === "elevenlabs" ? (
                "ElevenLabs"
              ) : (
                <strong className="warn">voix de secours {detail.voice_engine} (ElevenLabs n'a pas été utilisé)</strong>
              )}
            </>
          ) : null}
          {detail.locked ? <span className="pill pill-busy">tâche en cours</span> : null}
        </p>
        <ul className="step-details">
          {Object.entries(detail.steps ?? {})
            .filter(([, s]) => s.detail || s.error)
            .map(([name, s]) => (
              <li key={name} className={s.error ? "error" : "muted"}>
                {STEP_LABELS[name] ?? name} : {s.error ?? s.detail}
              </li>
            ))}
        </ul>
        {(detail.missing ?? []).length ? <p className="small muted">À venir : {(detail.missing ?? []).join(" · ")}</p> : null}
        {(detail.problems ?? []).map((p) => (
          <p key={p} className="small error">
            {p}
          </p>
        ))}
      </section>

      <section className={panel("card", "assemble")}>
        {(stages.length === 0 || current === "assemble") && <ReadingWarnings lines={detail.reading_warnings ?? []} />}
        {(stages.length === 0 || current === "assemble") && <AssemblyEffects run={detail.id} scenes={detail.scenes ?? []} disabled={busy} notMade={!detail.final} />}
        {current === "assemble" && canRun ? (
          <div className="actions">
            <button className="primary" disabled={busy} onClick={() => void runStage("assemble")}>
              {currentState?.status === "ready" ? "Assembler la vidéo" : "Réassembler"}
            </button>
          </div>
        ) : null}
        <h3>Liste de validation</h3>
        <ul className="checklist">
          {(detail.checklist ?? []).map((item) => (
            <li key={item.id}>
              <label>
                <input type="checkbox" checked={!!ticked[item.id]} onChange={() => toggle(item.id)} /> {item.label}
                {item.detail ? <span className="muted"> — {item.detail}</span> : null}
              </label>
            </li>
          ))}
        </ul>
        {detail.clips_estimate ? (
          <p className="small muted">
            Animation des {detail.clips_estimate.scenes} images clés ({detail.clips_estimate.model} via{" "}
            {detail.clips_estimate.provider}) : {detail.clips_estimate.seconds} s, ~{formatUsd(detail.clips_estimate.dollars)}
          </p>
        ) : null}
      </section>

      {detail.factcheck ? (
        <section className={panel("card", "factcheck")}>
          <h3>
            Vérification des faits{" "}
            {detail.factcheck.false_count ? <span className="pill pill-error">{detail.factcheck.false_count} fausse(s)</span> : null}
            {detail.factcheck.doubtful_count ? <span className="pill pill-busy">{detail.factcheck.doubtful_count} douteuse(s)</span> : null}
          </h3>
          {detail.factcheck.accepted_by_user && detail.factcheck.false_count ? (
            <p className="small warn">Affirmations fausses maintenues par vous (--accept-factcheck).</p>
          ) : null}
          {detail.factcheck.outdated ? <p className="small muted">Le script a changé depuis : la vérification sera refaite au prochain « Reprendre ».</p> : null}
          <FactcheckPanel
            run={detail.id}
            detail={detail}
            busy={busy}
            beforeSave={guardEdit("factcheck")}
            saved={onFactcheckFixed}
            recheck={() => void runStage("factcheck")}
          />
        </section>
      ) : null}

      {stages.some((s) => s.stage === "hook" && s.status !== "skipped") ? (
        <section className={panel("card", "hook")}>
          <h3>Accroche</h3>
          <HookPanel
            run={detail.id}
            busy={busy}
            version={detail.version}
            beforeSave={guardEdit("hook")}
            changed={(job) => {
              if (job) {
                setJobId(job.id);
                setJobRunning(true);
              }
              load();
            }}
            search={() => void runStage("hook")}
            keep={() => void validateCurrent(true)}
          />
        </section>
      ) : null}

      <section className={panel("card", "voice")}>
        <h3>Voix</h3>
        <VoicePlayer run={detail.id} detail={detail} seekRef={seek} />
        <ReadingWarnings lines={detail.reading_warnings ?? []} />
      </section>

      {(detail.cast ?? []).length ? (
        <section className={panel("card", "cast")}>
          <h3>Personnages</h3>
          <div className="cast">
            {(detail.cast ?? []).map((c) => (
              <figure key={c.id} className="cast-member">
                {c.image ? <img src={mediaUrl(detail.id, c.image)} alt={c.name} /> : <span className="thumb-empty">Pas encore dessiné</span>}
                <figcaption>
                  <strong>{c.name}</strong> <code>{c.id}</code>
                  {c.real_person ? <span className="pill">personne réelle</span> : null}
                  <span className={`badge badge-${c.image_kind}`}>{IMAGE_KINDS[c.image_kind ?? "missing"]}</span>
                  <div className="small muted">{c.look}</div>
                  {editingLook === c.id ? (
                    <LookEditor
                      run={detail.id}
                      value={c}
                      disabled={busy}
                      beforeSave={guardEdit("cast")}
                      onCancel={() => setEditingLook(null)}
                      onSaved={(result) => {
                        setEditingLook(null);
                        onSaved(result);
                      }}
                    />
                  ) : (
                    <div className="actions">
                      <button className="small" disabled={busy} onClick={() => setEditingLook(c.id)}>
                        Modifier le look
                      </button>
                      <button className="small" disabled={busy || !c.image} onClick={() => redraw(c.id)}>
                        Redessiner
                      </button>
                    </div>
                  )}
                  <ImageDrop url={`/api/runs/${encodeURIComponent(detail.id)}/images/cast/${encodeURIComponent(c.id)}`}
                    disabled={busy}
                    onDone={load}
                    beforeSave={guardEdit("cast")}
                  >
                    {null}
                  </ImageDrop>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      ) : null}

      {inBoard ? (
        <SceneBoard
          detail={detail}
          busy={busy}
          models={models}
          reload={load}
          onError={setActionError}
          onJob={(job) => {
            setJobId(job.id);
            setJobRunning(true);
            setSaved(null);
          }}
          onLegacy={() => setLegacy(true)}
          focusScene={focusScene}
          assembleReady={(stages.find((s) => s.stage === "assemble")?.status ?? "locked") !== "locked"}
          onAssemble={() => void runStage("assemble").then(() => setPicked("assemble"))}
        />
      ) : null}

      <section className={boardMode ? "card stage-closed" : panel("card", "keyframes", "clips")}>
        <h3>Scènes</h3>
        <div className="scenes">
          {scenesList.map((scene) => (
            <SceneCard
              key={scene.index}
              run={detail.id}
              scene={scene}
              onPlay={play}
              actions={sceneActions}
              animation={animation}
              select={
                stages.length === 0 || current === "clips"
                  ? {
                      checked: scene.selected,
                      disabled: busy || scene.clip?.status === "pending",
                      onChange: (checked) => selectOne(scene.index, checked),
                    }
                  : undefined
              }
            />
          ))}
        </div>
      </section>

      <section className={boardMode ? "card selection-bar stage-closed" : panel("card selection-bar", "clips")}>
        <div className="actions">
          <label>
            Modèle d'animation{" "}
            <select value={model?.id ?? ""} disabled={busy || models.length === 0} onChange={(e) => setPickedModel(e.target.value)}>
              {models.map((m) => (
                <option key={m.id} value={m.id} disabled={!m.key_set}>
                  {m.label} · {m.provider === "sandai" ? "Sand AI" : "WaveSpeedAI"} · {modelPrice(m)} · {m.min_duration}–{m.max_duration} s
                  {m.key_set ? "" : " · clé manquante"}
                  {m.default ? " · par défaut" : ""}
                </option>
              ))}
            </select>
          </label>
          {model && model.key_set && !model.default ? (
            <button className="small" disabled={busy} onClick={() => void setDefaultModel()}>
              Utiliser ce modèle par défaut
            </button>
          ) : null}
        </div>
        {model && !model.key_set ? (
          <p className="small warn">
            Clé {model.key} manquante pour {model.label} : <a href="#/reglages">ajoutez-la dans Réglages &gt; Clés</a>. Animer est désactivé.
          </p>
        ) : null}
        <div className="actions">
          <span>
            Animées : <strong>{sceneWord(chosen.length)} sur {scenesList.length}</strong>
          </span>
          <button disabled={busy} onClick={() => void selectScenes(null)}>
            Toutes
          </button>
          <button disabled={busy} onClick={() => void selectScenes([])}>
            Aucune
          </button>
          <button disabled={busy || noClip.length === 0} onClick={() => void selectScenes(noClip)}>
            Seulement les scènes sans clip
          </button>
        </div>
        {plan ? (
          <p className="small muted">
            {sceneWord(chosen.length)} · Sélection avec {model?.label} : ≈ {formatUsd(plan.usd_high)} (les clips déjà faits sont
            gardés, non refaits).
          </p>
        ) : detail.clips_estimate ? (
          <p className="small muted">
            Sélection : {detail.clips_estimate.seconds} s de clip, ≈ {formatUsd(detail.clips_estimate.dollars)} (clips déjà faits compris).
          </p>
        ) : null}
        {currentState ? (
          <div className="actions">
            {canRun && chosen.length > 0 ? (
              <button className="primary" disabled={busy || !model?.key_set} onClick={() => void runStage("clips")}>
                Animer {sceneWord(chosen.length)}
                {plan ? ` · ~${formatUsd(plan.usd_high)}` : ""}
              </button>
            ) : null}
            {canValidate ? (
              <button className="primary" disabled={busy} onClick={() => void validateCurrent(false)}>
                {chosen.length === 0 ? "Continuer sans animation et passer au montage" : "Valider et passer au montage"}
              </button>
            ) : null}
          </div>
        ) : null}
      </section>

      <section className={panel("card", "script")}>
        <h3>Script</h3>
        {editingTexts ? (
          <TextsEditor
            run={detail.id}
            value={{
              title: detail.title ?? "",
              description: detail.description ?? "",
              hashtags: detail.hashtags ?? [],
              setting: detail.setting ?? "",
              palette: detail.palette ?? "warm",
              emotion: detail.emotion ?? "",
              scenes: scenesList,
            }}
            castIds={(detail.cast ?? []).map((c) => c.id)}
            clipPrice={model ? modelPrice(model) : undefined}
            onRewrite={(scene, hint) => void rewriteMotion(scene, hint)}
            proposal={proposal}
            disabled={busy}
            beforeSave={guardEdit("script")}
            onCancel={() => setEditingTexts(false)}
            onSaved={(result) => {
              setEditingTexts(false);
              onSaved(result);
            }}
          />
        ) : (
          <ScriptReader detail={detail} busy={busy} onEdit={() => setEditingTexts(true)} onReview={reviewScript}
            onRewriteDuration={rewriteForDuration}
          />
        )}
      </section>

      {detail.final ? (
        <section className={panel("card", "assemble", "publish")}>
          <h3>Vidéo finale</h3>
          <video className="final" src={mediaUrl(detail.id, detail.final)} controls preload="metadata" />
          <PublishKit run={detail.id} onChange={load} />
          <ResultsBlock run={detail.id} />
        </section>
      ) : null}
    </article>
  );
}

/** Caption groups that go by too fast to be read (never blocking): the scene and the words in question. */
function ReadingWarnings({ lines }: { lines: string[] }) {
  if (!lines.length) return null;
  return (
    <div className="reading-warning small" role="status">
      <strong>Sous-titres trop rapides à lire :</strong>
      <ul>
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}
