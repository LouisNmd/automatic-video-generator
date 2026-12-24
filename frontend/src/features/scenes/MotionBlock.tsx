import { mediaUrl, type ClipModelView, type JobView, type SceneView } from "../../api/client";
import { startRunJob } from "../../api/runs";
import { partState, type Part } from "../../shared/board";
import { formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Checkbox, NumberInput, Select } from "../../ui/inputs";
import { Panel } from "../../ui/Panel";
import { TextArea } from "../../ui/TextArea";
import { Engine2DPanel } from "./Engine2DPanel";
import { PartPanel } from "./PartPanel";
import { MotionPlan } from "./ScenePlan";

interface Props {
  run: string;
  scene: SceneView;
  busy: boolean;
  reload: () => void;
  onError: (message: string | null) => void;
  onJob: (job: JobView) => void;
  marksHost: HTMLDivElement | null;
  onMarksOpen: (open: boolean) => void;
  onMode: (mode: string | null) => void;
  layerStatus: Record<string, string>;
  taskText: string | null;
  /** The paid clip settings only concern a scene in the « Clip IA » mode (or with a clip that wins). */
  animationShown: boolean;
  models: ClipModelView[];
  /** The model of this scene (its own, else the default one). */
  model: ClipModelView | undefined;
  clipPrice: number | null;
  warnings: string[];
  duration: string;
  setDuration: (value: string) => void;
  motion: string;
  setMotion: (value: string) => void;
  motionPrompt: string;
  setMotionPrompt: (value: string) => void;
  proposal?: { scene: number; motion: string; motion_fr?: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  onSelect: (checked: boolean) => void;
  onReopen: (part: Part) => void;
  patchScript: (patch: Record<string, unknown>) => Promise<void>;
  saveClip: (body: { model?: string | null; duration?: number | null }) => Promise<void>;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
}

/** The movement of a scene: the 2D engine and, for a scene animated by a model, its paid clip. */
export function MotionBlock({
  run,
  scene,
  busy,
  reload,
  onError,
  onJob,
  marksHost,
  onMarksOpen,
  onMode,
  layerStatus,
  taskText,
  animationShown,
  models,
  model,
  clipPrice,
  warnings,
  duration,
  setDuration,
  motion,
  setMotion,
  motionPrompt,
  setMotionPrompt,
  proposal,
  onRewrite,
  onSelect,
  onReopen,
  patchScript,
  saveClip,
  task,
}: Props) {
  const i = scene.index;
  const number = i + 1;
  const hasClip = !!scene.clip?.media;
  return (
    <Panel className="board-block" level={3} role="group" aria-label={`Mouvement de la scène ${number}`} title="Mouvement">
      <Engine2DPanel
        run={run}
        index={i}
        busy={busy}
        reload={reload}
        onError={onError}
        onJob={onJob}
        marksHost={marksHost}
        onMarksOpen={onMarksOpen}
        onMode={onMode}
        layerStatus={layerStatus}
        taskText={taskText}
      />
      {animationShown ? (
        <PartPanel scene={scene} name="animation" label="Clip IA" busy={busy} onReopen={onReopen}>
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
            run={run}
            onTranslated={reload}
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
                  startRunJob(run, {
                    action: hasClip ? "regenerate" : "animate",
                    step: hasClip ? "clips" : undefined,
                    scenes: [i],
                    model: model?.id,
                    confirmed,
                  }),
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
        </PartPanel>
      ) : null}
    </Panel>
  );
}
