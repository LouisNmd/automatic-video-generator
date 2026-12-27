import { getDiagram, prepareDiagram, type DiagramView } from "../api/diagram";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  type ClipModelView,
  type FactcheckFixed,
  type JobView,
  type Plan,
  type RunDetail,
  type SceneView,
  type ScriptSaved,
  type StageState,
} from "../api/client";
import { useAskUnsaved, useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import type { Draft } from "./drafts";
import { useLeaveGuard } from "./drafts";
import type { JobInfo } from "./JobPanel";
import { anySceneMade, boardStages, hasBoard, sceneDrafts, type PlanProposal } from "./board";
import type { RunActionBody } from "./runActions";
import { runJobs } from "../api/jobs";
import { getRun, listClipModels, runBase, runEventsUrl, runStage as startStage, stagePlan, startAuto, startRunJob, validateStage } from "../api/runs";
import { rewriteMotion as motion, validateScene as postSceneValidation } from "../api/scenes";
import { proofreadScript as proofread, reviewScript as review, rewriteScript as rewrite, saveScript, writeScenePlan } from "../api/script";

/**
 * Everything the stages of the « Vidéo » page share (#225): the run and its live updates, the task being
 * followed, the stage shown, the confirmed paid actions and the drafts that must survive a change of stage.
 */
export function useRun(id: string, stage?: string, scene?: number) {
  const ask = useConfirm();
  const askText = useConfirmText();
  const askUnsaved = useAskUnsaved();
  // Editors with unsaved changes (#311): filled by ``useUnsaved``.
  const drafts = useRef(new Map<string, Draft>());
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seek = useRef<((t: number) => void) | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobRunning, setJobRunning] = useState(false);
  // What the task being followed is doing, for the stages whose result it is about to bring (#229).
  const [jobInfo, setJobInfo] = useState<JobInfo | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState<ScriptSaved | null>(null);
  // Open editors live here, not in their stage: a stage that is not shown is not mounted.
  const [editingTexts, setEditingTexts] = useState(false);
  const [editingLook, setEditingLook] = useState<string | null>(null);
  // The scene shown in the scene board (0-based; the address and the screen say N + 1).
  // The contact sheet replaces the scene shown (#235); « Revenir à la scène N » in the bar closes it.
  const [sheet, setSheet] = useState(false);
  const [sceneIndex, setSceneIndex] = useState<number | null>(scene ?? null);
  const setFocusScene = useCallback((focus: { index: number; seq: number }) => setSceneIndex(focus.index), []);
  // The scene whose animation Claude is rewriting, and the proposal it gave back (kept in the draft, not saved).
  const [rewriting, setRewriting] = useState<number | null>(null);
  const [proposal, setProposal] = useState<{ scene: number; motion: string; motion_fr?: string; seq: number } | null>(null);
  // The shot Claude proposed for a scene added by hand (#300), until the person saves it.
  const [planProposal, setPlanProposal] = useState<PlanProposal | null>(null);
  const [models, setModels] = useState<ClipModelView[]>([]);
  const [picked, setPicked] = useState<string | null>(stage === "scenes" ? "keyframes" : (stage ?? null));
  const [runPlan, setRunPlan] = useState<{ key: string; plan: Plan | null } | null>(null);
  const base = runBase(id);

  const loadModels = useCallback(
    () =>
      listClipModels().then(
        (list) => setModels(Array.isArray(list) ? list : []),
        () => setModels([]),
      ),
    [],
  );
  useEffect(() => {
    void loadModels();
  }, [loadModels]);

  // The animation model: the default one (clips.model), changed from the scene board.
  const model = models.find((m) => m.default);
  const modelId = model?.id ?? null;

  // The validation stages: the one shown is the one picked, else the first one not validated yet.
  const stages: StageState[] = detail?.stages ?? [];
  // A stage that does not apply (« skipped ») is never opened by itself (#224).
  const firstOpen =
    stages.find((s) => s.status !== "validated" && s.status !== "skipped")?.stage ?? stages[stages.length - 1]?.stage ?? null;
  const current = picked && stages.some((s) => s.stage === picked) ? picked : firstOpen;
  const boardMode = !!detail && hasBoard(detail);
  // « Scènes » is shown for both engine stages, whatever their state (#372).
  const inBoard = current === "keyframes" || current === "clips";
  const viewStages = boardStages(stages, detail?.scenes ?? []);
  const castPending = stages.some((s) => s.stage === "cast" && !["validated", "skipped"].includes(s.status));
  // Reopened characters do not hide the scenes already made.
  const showBoard =
    boardMode &&
    (!stages.some((s) => s.stage === "cast" && !["validated", "stale", "skipped"].includes(s.status)) ||
      anySceneMade(detail?.scenes ?? []));
  // The first earlier stage still to validate: what a locked « Scènes » step names.
  const scenesAt = viewStages.findIndex((s) => s.stage === "scenes");
  const scenesBlocker =
    viewStages.slice(0, Math.max(scenesAt, 0)).find((s) => s.status !== "validated" && s.status !== "skipped") ?? null;
  // ⌘ Entrée on « Scènes » assembles, when every scene has its image and nothing before holds it back (#481).
  const assembleFromBoard = () => {
    const locked = stages.find((s) => s.stage === "assemble")?.status === "locked";
    if (busy || locked || scenesBlocker || (detail?.readiness?.missing_images ?? []).length > 0) return;
    void runStage("assemble").then(() => go("assemble"));
  };
  const viewCurrent = inBoard ? "scenes" : current;
  const currentIndex = stages.findIndex((s) => s.stage === current);
  // The title carries the number and the name the stepper shows: the same list feeds both (#224).
  const viewIndex = viewStages.findIndex((s) => s.stage === viewCurrent);
  const viewStageTitle = viewIndex >= 0 ? `${viewIndex + 1}. ${viewStages[viewIndex].label}` : "";
  const currentState = currentIndex >= 0 ? stages[currentIndex] : null;
  // A stage that does not apply to this video (« Accroche » switched off, or a run made before it) is passed.
  const nextStage = currentIndex >= 0 ? (stages.slice(currentIndex + 1).find((s) => s.status !== "skipped")?.stage ?? null) : null;
  // What « Lancer » would pay for the stage shown: only that button starts anything (#292).
  // « Publication » and « Ambiance » (#407) have nothing to start.
  const startsNothing = current === "publish" || current === "mood";
  const runnable = !!currentState && !startsNothing && ["ready", "failed", "stale"].includes(currentState.status);
  const planKey = `${current}|${modelId ?? ""}|${detail?.version ?? ""}`;
  useEffect(() => {
    if (!runnable || !current) return;
    const key = `${current}|${modelId ?? ""}|${detail?.version ?? ""}`;
    
    stagePlan(id, current, modelId).then(
      (p) => setRunPlan({ key, plan: p }),
      () => setRunPlan({ key, plan: null }),
    );
  }, [id, runnable, current, modelId, detail?.version]);
  const runCost = runnable && runPlan && runPlan.key === planKey ? runPlan.plan : null;
  useEffect(() => {
    // The stage shown is kept in the address, so that reloading or going back shows the same one.
    if (!current || stages.length === 0) return;
    // In the scene board the address names the scene (1-based): #/run/<id>/scenes/6.
    const hash =
      inBoard && sceneIndex !== null
        ? `#/run/${encodeURIComponent(id)}/scenes/${sceneIndex + 1}`
        : `#/run/${encodeURIComponent(id)}/${inBoard ? "scenes" : current}`;
    if (window.location.hash !== hash) window.history.replaceState(null, "", hash);
  }, [id, current, stages.length, inBoard, sceneIndex]);

  const load = useCallback(
    () =>
      getRun(id).then(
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
    runJobs(id).then(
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
    const source = new EventSource(runEventsUrl(id));
    source.addEventListener("changed", () => load());
    return () => source.close();
  }, [id, load]);

  const busy = jobRunning || !!detail?.locked;
  /** True while the task being followed is in this step (``script``, ``factcheck``, ``hook``, ``voice``, ``visuals``…). */
  const working = (step: string) => !!jobInfo?.running && jobInfo.active.includes(step);
  const scenesList: SceneView[] = detail?.scenes ?? [];
  const canValidate = currentState !== null && current !== "publish" && ["to_validate", "stale"].includes(currentState.status);
  const canRun = currentState !== null && !startsNothing && ["ready", "failed", "stale"].includes(currentState.status);
  const labelOf = (name: string | null) => stages.find((s) => s.stage === name)?.label ?? name ?? "";
  /** True when this stage is shown (every stage while the run has none yet). */
  const shows = (...names: string[]) => stages.length === 0 || names.includes(current ?? "");

  /**
   * Before anything is sent or left behind: when an editor holds unsaved changes, asks whether to save them first,
   * drop them or stop. False = do nothing at all.
   */
  const confirmLeave = async () => {
    const scenesDrafts = sceneDrafts(id, detail?.scenes ?? []);
    const open = [
      ...[...drafts.current.values()],
      ...scenesDrafts.map(
        ({ patch, discard }): Draft => ({
          discard,
          save: () =>
            saveScript(id, { scenes: [patch] }).then(
              () => {
                discard();
                load();
                return true;
              },
              (e: Error) => {
                setActionError(e.message);
                return false;
              },
            ),
        }),
      ),
    ];
    if (open.length === 0) return true;
    const answer = await askUnsaved();
    if (answer === "cancel") return false;
    for (const draft of open) {
      if (answer === "discard") draft.discard();
      else if (!(await draft.save())) return false;
    }
    drafts.current.clear();
    return true;
  };

  useLeaveGuard(confirmLeave);

  /** Shows a stage; the unsaved changes of the stage left are asked about first. */
  const go = async (name: string) => {
    if (name !== current && !(await confirmLeave())) return;
    setPicked(name);
  };

  /** Opens a stage and, when a line or an alert is about a scene, that scene (the board for the stages it draws). */
  const openAt = (stageName: string, sceneNumber: number | null) => {
    const onBoard = boardMode && sceneNumber !== null && ["keyframes", "clips", "assemble"].includes(stageName);
    const target = onBoard || stageName === "clips" ? "keyframes" : stageName;
    void go(target).then(() => {
      if (sceneNumber !== null) setFocusScene({ index: sceneNumber, seq: Date.now() });
    });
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
  const post =
    (send: (run: string, body: object) => Promise<JobView>, body: Record<string, unknown>) => (confirmed: boolean) =>
      send(id, { ...body, confirmed });

  const guarded = async (start: () => Promise<void>) => {
    if (await confirmLeave()) await start();
  };
  const runAction = (body: RunActionBody, title: string, warning?: string) =>
    guarded(() => startJob(title, post(startRunJob, { ...body }), warning));
  const finishAllInOne = () =>
    guarded(() => startJob(detail?.finish_label ?? "Terminer d'une traite", post(startAuto, {})));
  const runStage = (name: string) =>
    guarded(() => startJob(`Lancer « ${labelOf(name)} »`, post((run, sent) => startStage(run, name, sent), { model: modelId })));
  // The folded blocks of « Script »: a review the person asks for opens its own, so that its result is seen (#407).
  const [opened, setOpened] = useState({ review: false, proofreading: false });
  // « Schéma animé » (#516): read again whenever a file of the run changes.
  const [diagram, setDiagram] = useState<DiagramView | null>(null);
  const loaded = !!detail;
  useEffect(() => {
    if (!loaded) return;
    getDiagram(id).then(
      (view) => setDiagram(view ?? null),
      () => setDiagram(null),
    );
  }, [id, loaded, detail?.version]);
  const prepare = () => guarded(() => startJob("Préparer le schéma", post(prepareDiagram, {})));
  const setOpen = useCallback(
    (block: "review" | "proofreading", open: boolean) =>
      setOpened((all) => (all[block] === open ? all : { ...all, [block]: open })),
    [],
  );
  const proofreadScript = () =>
    guarded(() => startJob("Relire l'orthographe", post(proofread, {}), undefined, () => setOpen("proofreading", true)));
  const [instructions, setInstructions] = useState("");
  const rewriteScript = (includePoints: boolean) =>
    guarded(() => startJob("Réécrire le script", post(rewrite, { instructions, include_points: includePoints })));
  const reviewScript = () =>
    guarded(() => startJob("Relire le script", post(review, {}), undefined, () => setOpen("review", true)));
  const rewriteForDuration = ([low, high]: [number, number]) =>
    guarded(() =>
      startJob(`Réécrire le script en ${low}-${high} s`, post(startRunJob, { action: "regenerate", step: "script", duration: [low, high] })),
    );
  const rewriteMotion = (scene: number, hint: string) =>
    guarded(() =>
      startJob(`Réécrire l'animation (scène ${scene + 1})`, post((run, sent) => motion(run, scene, sent), { hint: hint.trim() || null }), undefined, () =>
        setRewriting(scene),
      ),
    );
  const proposePlan = (scene: number) =>
    guarded(() => startJob(`Écrire le plan de la scène ${scene + 1}`, post((run, sent) => writeScenePlan(run, scene, sent), {})));
  const followJob = (job: JobView | null | undefined) => {
    if (job) {
      setJobId(job.id);
      setJobRunning(true);
      setSaved(null);
    }
  };

  /** Validates the stage shown and opens the next one; nothing is started by it (#292). */
  const validateCurrent = async (acceptFactcheck = false) => {
    if (!current || !currentState || !(await confirmLeave())) return;
    const title = `Valider « ${currentState.label} »`;
    setActionError(null);
    try {
      const result = await withConfirmation(
        ask,
        title,
        (confirmed) =>
          validateStage(id, current, { continue: false, accept_factcheck: acceptFactcheck, model: modelId, confirmed }),
        acceptFactcheck ? "Les affirmations jugées fausses resteront dans la vidéo." : undefined,
      );
      if (result) {
        // The drafts were dealt with before the request: nothing is asked a second time.
        setPicked(nextStage ?? current);
        load();
      }
    } catch (e) {
      setActionError((e as Error).message);
    }
  };

  /**
   * Validates every part of a scene in one gesture (#234) and opens the scene the server names next. A second
   * press while the first is running does nothing.
   */
  const validatingScene = useRef(false);
  const validateScene = async (index: number) => {
    if (validatingScene.current) return;
    validatingScene.current = true;
    if (!(await confirmLeave())) {
      validatingScene.current = false;
      return;
    }
    setActionError(null);
    try {
      const result = await postSceneValidation(id, index);
      if (result.next_scene !== null && result.next_scene !== undefined) setSceneIndex(result.next_scene);
      load();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      validatingScene.current = false;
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

  return {
    id, detail, error, load, ask, askText, seek, busy, base,
    jobId, jobRunning, setJobRunning, jobInfo, setJobInfo, working, followJob, actionError, setActionError, notice, saved, setSaved,
    editingTexts, setEditingTexts, editingLook, setEditingLook, sceneIndex, setSceneIndex, sheet, setSheet, setFocusScene,
    rewriting, setRewriting, proposal, setProposal, planProposal, setPlanProposal, proposePlan,
    models, model, modelId, loadModels, runCost,
    stages, current, currentState, nextStage, boardMode, showBoard, castPending, scenesBlocker, inBoard, viewStages, viewCurrent, viewStageTitle, assembleFromBoard,
    canValidate, canRun, shows, go, openAt, finishAllInOne, labelOf,
    scenesList,
    runAction, runStage, reviewScript, proofreadScript, rewriteScript, instructions, setInstructions, rewriteForDuration, rewriteMotion, validateCurrent, validateScene,
    onSaved, onFactcheckFixed, guardEdit, drafts, opened, setOpen,
    diagram, setDiagram, prepareDiagram: prepare,
  };
}

export type RunCtx = Omit<ReturnType<typeof useRun>, "detail"> & { detail: RunDetail };
