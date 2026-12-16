import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  json,
  type ClipModelView,
  type FactcheckFixed,
  type JobView,
  type Plan,
  type RunDetail,
  type SceneView,
  type ScriptSaved,
  type StageResult,
  type StageState,
} from "../../api/client";
import { useConfirm, useConfirmText, withConfirmation } from "../../components/Confirm";
import { boardStages, hasBoard } from "../../components/SceneBoard";
import type { Animation, RunActionBody, SceneActions } from "./shared";

/**
 * Everything the stages of the « Vidéo » page share (#225): the run and its live updates, the task being
 * followed, the stage shown, the confirmed paid actions and the drafts that must survive a change of stage.
 */
export function useRun(id: string, stage?: string) {
  const ask = useConfirm();
  const askText = useConfirmText();
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seek = useRef<((t: number) => void) | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobRunning, setJobRunning] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState<ScriptSaved | null>(null);
  // Open editors live here, not in their stage: a stage that is not shown is not mounted.
  const [editingTexts, setEditingTexts] = useState(false);
  const [editingLook, setEditingLook] = useState<string | null>(null);
  const [focusScene, setFocusScene] = useState<{ index: number; seq: number } | null>(null);
  const [legacy, setLegacy] = useState(false);
  // The scene whose animation Claude is rewriting, and the proposal it gave back (kept in the draft, not saved).
  const [rewriting, setRewriting] = useState<number | null>(null);
  const [proposal, setProposal] = useState<{ scene: number; motion: string; seq: number } | null>(null);
  const [models, setModels] = useState<ClipModelView[]>([]);
  const [pickedModel, setPickedModel] = useState<string | null>(null);
  const [plans, setPlans] = useState<{ key: string; plan: Plan | null } | null>(null);
  const [picked, setPicked] = useState<string | null>(stage ?? null);
  const [nextPlan, setNextPlan] = useState<{ key: string; plan: Plan | null } | null>(null);
  const base = `/api/runs/${encodeURIComponent(id)}`;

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
    api<Plan>(`${base}/plan?action=animate&model=${encodeURIComponent(modelId)}`).then(
      (p) => setPlans({ key, plan: p }),
      () => setPlans({ key, plan: null }),
    );
  }, [base, modelId, detail]);
  const plan = plans && plans.key === planKey ? plans.plan : null;

  // The validation stages: the one shown is the one picked, else the first one not validated yet.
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
    const withModel = modelId ? `&model=${encodeURIComponent(modelId)}` : "";
    api<Plan>(`${base}/plan?stage=${encodeURIComponent(nextStage)}${withModel}`).then(
      (p) => setNextPlan({ key, plan: p }),
      () => setNextPlan({ key, plan: null }),
    );
  }, [base, nextStage, modelId, detail?.version]);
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
    const source = new EventSource(`${base}/events`);
    source.addEventListener("changed", () => load());
    return () => source.close();
  }, [base, load]);

  const busy = jobRunning || !!detail?.locked;
  const scenesList: SceneView[] = detail?.scenes ?? [];
  const chosen = scenesList.filter((s) => s.selected).map((s) => s.index);
  const noClip = scenesList.filter((s) => s.clip?.status === "missing").map((s) => s.index);
  const pendingScenes = scenesList.filter((s) => s.clip?.status === "pending").map((s) => s.index);
  const animation: Animation = { model, label: (label) => models.find((m) => m.id === label)?.label ?? label };
  const canValidate = currentState !== null && current !== "publish" && ["to_validate", "stale"].includes(currentState.status);
  const canRun = currentState !== null && current !== "publish" && ["ready", "failed", "stale"].includes(currentState.status);
  const labelOf = (name: string | null) => stages.find((s) => s.stage === name)?.label ?? name ?? "";
  /** True when this stage is shown (every stage while the run has none yet). */
  const shows = (...names: string[]) => stages.length === 0 || names.includes(current ?? "");

  /** Shows a stage; an open editor of the stage left would lose its draft, so it is asked first. */
  const go = async (name: string) => {
    if ((editingTexts && name !== "script") || (editingLook !== null && name !== "cast")) {
      const ok = await askText("Quitter sans enregistrer ?", "Les modifications en cours dans cette étape seront perdues.", "Quitter");
      if (!ok) return;
      setEditingTexts(false);
      setEditingLook(null);
    }
    setPicked(name);
  };

  /** One task: asks for the confirmation of a paid action, then follows the task it started. */
  const startJob = async (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string, started?: () => void) => {
    setActionError(null);
    try {
      const job = await withConfirmation(ask, title, send, warning);
      if (job) {
        setJobId(job.id);
        setJobRunning(true);
        setSaved(null);
        started?.();
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };
  const post = (path: string, body: Record<string, unknown>) => (confirmed: boolean) =>
    api<JobView>(`${base}${path}`, json("POST", { ...body, confirmed }));

  const runAction = (body: RunActionBody, title: string, warning?: string) => startJob(title, post("/jobs", { ...body }), warning);
  const runStage = (name: string) => startJob(`Lancer « ${labelOf(name)} »`, post(`/stages/${name}/run`, { model: modelId }));
  const reviewScript = () => startJob("Relire le script", post("/script/review", {}));
  const rewriteForDuration = ([low, high]: [number, number]) =>
    startJob(`Réécrire le script en ${low}-${high} s`, post("/jobs", { action: "regenerate", step: "script", duration: [low, high] }));
  const rewriteMotion = (scene: number, hint: string) =>
    startJob(`Réécrire l'animation (scène ${scene + 1})`, post(`/scenes/${scene}/motion`, { hint: hint.trim() || null }), undefined, () =>
      setRewriting(scene),
    );
  const followJob = (job: JobView | null | undefined) => {
    if (job) {
      setJobId(job.id);
      setJobRunning(true);
      setSaved(null);
    }
  };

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
            `${base}/stages/${current}/validate`,
            json("POST", { continue: nextStage !== null, accept_factcheck: acceptFactcheck, model: modelId, confirmed }),
          ),
        acceptFactcheck ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
      );
      if (result) {
        if (result.job) {
          setJobId(result.job.id);
          setJobRunning(true);
        }
        await go(nextStage ?? current);
        load();
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  /** Saves the selection (null = every scene). A scene whose clip is running stays selected. */
  const selectScenes = async (scenes: number[] | null) => {
    setActionError(null);
    const body = scenes === null ? null : [...new Set([...scenes, ...pendingScenes])].sort((a, b) => a - b);
    try {
      await api<Plan>(`${base}/clips/selection`, json("PUT", { scenes: body }));
      load();
    } catch (e) {
      setActionError((e as Error).message);
    }
  };
  const selectOne = (index: number, checked: boolean) => {
    const set = new Set(chosen);
    if (checked) set.add(index);
    else set.delete(index);
    void selectScenes(set.size === scenesList.length ? null : [...set]);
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

  const onSaved = (result: ScriptSaved) => {
    setSaved(result);
    load();
  };
  const onFactcheckFixed = (result: FactcheckFixed) => {
    setNotice((result.warnings ?? []).join(" ") || null);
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
    return askText("Enregistrer ?", "Les étapes suivantes qui dépendent de ce changement passeront à revalider.", "Enregistrer");
  };

  const sceneActions: SceneActions = {
    guard: guardEdit("keyframes"),
    editTexts: () => {
      setEditingLook(null);
      setPicked("script");
      setEditingTexts(true);
    },
    busy,
    castIds: (detail?.cast ?? []).map((c) => c.id),
    run: (body, title, warning) => void runAction(body, title, warning),
    saved: onSaved,
    reload: load,
  };

  return {
    id, detail, error, load, ask, askText, seek, busy, base,
    jobId, jobRunning, setJobRunning, followJob, actionError, setActionError, notice, saved, setSaved,
    editingTexts, setEditingTexts, editingLook, setEditingLook, focusScene, setFocusScene, legacy, setLegacy,
    rewriting, setRewriting, proposal, setProposal,
    models, model, modelId, setPickedModel, plan, nextCost,
    stages, current, currentState, nextStage, manualNext, boardMode, inBoard, viewStages, viewCurrent, viewStageTitle,
    canValidate, canRun, shows, go, labelOf,
    scenesList, chosen, noClip, animation, sceneActions,
    runAction, runStage, reviewScript, rewriteForDuration, rewriteMotion, validateCurrent,
    selectScenes, selectOne, setDefaultModel, onSaved, onFactcheckFixed, guardEdit,
  };
}

export type RunCtx = Omit<ReturnType<typeof useRun>, "detail"> & { detail: RunDetail };
