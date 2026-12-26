import { useRef, useState } from "react";
import { mediaUrl, type AmbienceView, type ClipModelView, type JobView, type RunDetail, type SceneView } from "../../api/client";
import { clipPlanPath, redrawImagePlanPath, runBase, voiceAgainPlan } from "../../api/runs";
import type { DiagramView } from "../../api/diagram";
import { previewScene, saveAssembly as putAssembly, setSceneClip, validateScenePart } from "../../api/scenes";
import { saveScript } from "../../api/script";
import { NOT_EDITING, PARTS, PART_LABELS, PART_STATUS_TEXT, partState, type Part } from "../../shared/board";
import { useConfirmText } from "../../shared/Confirm";
import { useDraft } from "../../shared/drafts";
import { ImageLoading } from "../../shared/Loading";
import { STEP_LABELS, formatUsd } from "../../format";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";
import { Panel } from "../../ui/Panel";
import { TextArea } from "../../ui/TextArea";
import { DiagramBlock } from "./DiagramBlock";
import { ImageBlock } from "./ImageBlock";
import { MontageBlock } from "./MontageBlock";
import { MotionBlock } from "./MotionBlock";
import { PART_TONES, type Assembly } from "./sceneModel";
import { usePrice } from "./usePrice";

interface PanelProps {
  cast: NonNullable<RunDetail["cast"]>;
  proposal?: { scene: number; motion: string; motion_fr?: string; seq: number } | null;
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
  /** The sheets of the video, when it is edited as a « schéma animé ». */
  diagram?: DiagramView | null;
  onDiagram?: (view: DiagramView) => void;
}

/** One scene: its image and preview, its text and its three blocks. The typed drafts are kept here. */
export function ScenePanel({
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
  diagram,
  onDiagram,
}: PanelProps) {
  const base = runBase(run);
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
  const [motion, setMotion] = useDraft(`${draftKey}:shot-motion`, scene.shot?.motion_fr ?? scene.shot?.motion ?? "");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [saved, setSaved] = useState<string | null>(null);
  const [mode, setMode] = useState<string | null>(null);
  // The marks to check open large in place of the image (#233): the 2D panel renders them into this element.
  const [marksHost, setMarksHost] = useState<HTMLDivElement | null>(null);
  const [motionMarks, setMarksOpen] = useState(false);
  const [boxing, setBoxing] = useState(false);
  const marksOpen = motionMarks || boxing;
  const beforePreviewRef = useRef<(() => Promise<boolean>) | null>(null);
  // Number of versions when the person asked for a redraw (#238): one more means « old and new side by side ».
  const [comparedFrom, setComparedFrom] = useState<number | null>(null);
  const [duration, setDuration] = useDraft(
    `${draftKey}:duration`,
    scene.clip_duration_choice != null ? String(scene.clip_duration_choice) : "",
  );
  const fail = (e: unknown) => onError((e as Error).message);
  const redrawPrice = usePrice(redrawImagePlanPath(run, i), version);

  const patchScript = async (patch: Record<string, unknown>) => {
    onError(null);
    try {
      await saveScript(run, { scenes: [{ index: i, ...patch }] });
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
      const plan = await voiceAgainPlan(run);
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

  const reopen = async (part: Part) => {
    onError(null);
    try {
      await validateScenePart(run, i, part, "reopen");
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const saveClip = async (body: { model?: string | null; duration?: number | null }) => {
    onError(null);
    try {
      const result = await setSceneClip(run, i, body);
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
      await putAssembly(run, { flash_scenes: flash, ...body });
      setSaved("Enregistré");
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const is2d = mode === "2d";

  const preview = async () => {
    onError(null);
    if (beforePreviewRef.current && !(await beforePreviewRef.current())) return;
    try {
      const job = await previewScene(run, i);
      onJob(job);
    } catch (e) {
      fail(e);
    }
  };
  // The paid clip settings only concern a scene in the « Clip IA » mode (or with a clip that wins): the server decides.
  const animationShown = scene.animation_shown ?? true;
  const model = models.find((m) => m.id === (scene.clip_model_choice ?? models.find((m) => m.default)?.id));
  const hasClip = !!scene.clip?.media;
  const clipPrice = usePrice(clipPlanPath(run, i, animationShown, hasClip, model?.id), version);
  const costs = Object.entries(scene.cost_by_step ?? {});
  const ownStatuses = PARTS.filter((name) => name !== "animation" || animationShown);

  return (
    <article className="scene scene-panel" aria-label={`Scène ${number}`}>
      <div className="scene-media">
        <div className="scene-frame">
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
            <Button size="small" className="preview-again" disabled={busy} onClick={() => preview()}>
              Aperçu à refaire · gratuit
            </Button>
          ) : null}
        </div>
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
          <MotionBlock
            run={run}
            scene={scene}
            busy={busy}
            reload={reload}
            onError={onError}
            onJob={onJob}
            marksHost={marksHost}
            onMarksOpen={setMarksOpen}
            onMode={setMode}
            layerStatus={layerStatus}
            taskText={taskText}
            animationShown={animationShown}
            models={models}
            model={model}
            clipPrice={clipPrice}
            warnings={warnings}
            duration={duration}
            setDuration={setDuration}
            motion={motion}
            setMotion={setMotion}
            motionPrompt={motionPrompt}
            setMotionPrompt={setMotionPrompt}
            proposal={proposal}
            onRewrite={onRewrite}
            onSelect={onSelect}
            onReopen={reopen}
            patchScript={patchScript}
            saveClip={saveClip}
            task={task}
          />
          <ImageBlock
            run={run}
            base={base}
            scene={scene}
            busy={busy}
            version={version}
            cast={cast}
            draftKey={draftKey}
            drawing={drawing}
            is2d={is2d}
            redrawPrice={redrawPrice}
            imagePrompt={imagePrompt}
            setImagePrompt={setImagePrompt}
            comparedFrom={comparedFrom}
            setComparedFrom={setComparedFrom}
            archiveEnabled={archiveEnabled}
            reload={reload}
            onError={onError}
            onJob={onJob}
            onReopen={reopen}
            patchScript={patchScript}
            task={task}
          />
          <MontageBlock
            run={run}
            scene={scene}
            busy={busy}
            is2d={is2d}
            assembly={assembly}
            ambience={ambience}
            onAmbience={onAmbience}
            saveAssembly={saveAssembly}
            preview={preview}
            reload={reload}
            onError={onError}
            onReopen={reopen}
            task={task}
            diagram={
              diagram?.active && onDiagram ? (
                <DiagramBlock
                  run={run}
                  scene={scene}
                  view={diagram}
                  busy={busy}
                  onView={onDiagram}
                  reload={reload}
                  onError={onError}
                  host={marksHost}
                  onBoxing={setBoxing}
                  beforePreviewRef={beforePreviewRef}
                />
              ) : undefined
            }
          />
        </div>
      </div>
    </article>
  );
}
